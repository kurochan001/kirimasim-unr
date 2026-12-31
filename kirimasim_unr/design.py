"""Cross-check the plan with ``kirimasim inspect`` (kirimasim P8 M1, INTROSPECTION_SPEC).

Two queries, each with every instance below (``--depth=all``): the
simulated DUT instance (the original run's top and sources), and the DUT
elaborated alone from ``formal.source`` with ``formal.top`` as its top,
which is what the checkers and the replay see.

- The instance is a module whose definition is ``formal.top``, defined in
  ``formal.source``. Otherwise the plan names another design (exit 2).
- The clock is a one-bit input, and the other inputs are ``formal.inputs``
  by name and width (exit 2 when not: spec decision D1).
- The two hierarchies have the same instances of the same definitions
  from the same files. A testbench ``bind`` whose ports are all inputs
  only observes, like the testbench; another bind, or any other
  difference, makes the points UNSUPPORTED (HIERARCHY_DIFFERS).
- Every parameter of every instance has the value it has in the DUT alone
  (a ``defparam`` from the testbench can reach an instance inside the
  DUT). Otherwise the search and the replay check another model: the
  points are UNSUPPORTED (PARAMETERS_OVERRIDDEN), and a plan that declared
  no override (``formal.parameter_overrides: {}``) is wrong (exit 2). When
  they agree, the parameters are confirmed (requirement K2), even without
  the declaration.
- Ports UNR cannot drive (inout, ref, interface, unnamed, or an input that
  is not one packed integral value) make the points UNSUPPORTED
  (PORT_NOT_SUPPORTED).

A simulator without the subcommand, or a query that fails, leaves
everything as it was before P8 M1 (status UNAVAILABLE): no decision gets
weaker for want of a query; a query only adds evidence or stops a plan
that does not fit the design.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import procs
from .coverage import SimulationRun
from .errors import InputError
from .jsonutil import JsonError, load_json_strict
from .plan import IDENTIFIER, Plan

SCHEMA = "kirimasim.introspect/1"
TIMEOUT_S = 120
CHECKED = "CHECKED"
UNAVAILABLE = "UNAVAILABLE"
PORT_NOT_SUPPORTED = "PORT_NOT_SUPPORTED"
PARAMETERS_OVERRIDDEN = "PARAMETERS_OVERRIDDEN"
HIERARCHY_DIFFERS = "HIERARCHY_DIFFERS"


@dataclass
class Inspection:
    record: dict[str, Any]
    files: dict[str, bytes] = field(default_factory=dict)  # Evidence, by file name.
    unsupported: tuple[str, str] | None = None  # (reason, message) for every point to search.
    parameters_confirmed: bool = False
    bound: tuple[str, ...] = ()  # Instances that a testbench bind adds to the DUT, by path.

    # Names and full-width bits of non-local integral parameters without overrides.
    # None means that the elaboration cannot substantiate a generated table.
    defaults: dict[str, str] | None = None
    input_aliases: tuple[tuple[str, str], ...] = ()
    # Relative paths in the standalone DUT. A testbench bind cannot add a target.
    modules: dict[str, str] = field(default_factory=dict)

    @property
    def checked(self) -> bool:
        return self.record["status"] == CHECKED


def inspect(simulator: Path, plan: Plan, run: SimulationRun) -> Inspection:
    work = Path(tempfile.mkdtemp(prefix="kirimasim-unr-inspect-"))
    try:
        return _inspect(simulator, plan, run, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _inspect(simulator: Path, plan: Plan, run: SimulationRun, work: Path) -> Inspection:
    files: dict[str, bytes] = {}
    queries: dict[str, Any] = {}
    documents: dict[str, Any] = {}
    unit = ["--single-unit"] if "--single-unit" in run.options else []
    sources = plan.formal_sources or (plan.formal_source,)
    dut_options = [f"--top={plan.formal_top}", *(unit if plan.formal_sources else [])]
    calls = {
        # The simulated instance, as the original run elaborated it.
        "simulation": ([f"--top={plan.top}", *unit, *run.sources, f"--instance={plan.instance}", "--depth=all"],
                       [f"--top={plan.top}", *unit, *run.sources, f"--instance={plan.instance}", "--depth=all"],
                       run.directory),
        # The DUT alone, as the checkers and the replay elaborate it.
        "dut": ([*dut_options, *(str(s.path) for s in sources), f"--instance={plan.formal_top}",
                 "--depth=all"],
                [*dut_options, *(s.text for s in sources), f"--instance={plan.formal_top}",
                 "--depth=all"], None),
    }
    for name, (args, shown, cwd) in calls.items():
        argv = [str(simulator), "inspect", *args, "--format=json"]
        display = ["kirimasim", "inspect", *shown, "--format=json"]
        stdout, stderr = work / f"{name}.json", work / f"{name}-stderr.txt"
        execution = procs.run(argv, cwd or work, TIMEOUT_S, stdout, stderr, display)
        queries[name] = execution.record()
        files[f"{name}.json"] = stdout.read_bytes()
        files[f"{name}-stderr.txt"] = stderr.read_bytes()
        problem = None
        if execution.timed_out:
            problem = f"{TIMEOUT_S} 秒で終わりませんでした"
        elif execution.returncode != 0:
            problem = (f"終了値 {execution.returncode} でした（P8 M1 の inspect のない kirimasim か、"
                       "照会できない設計です）")
        else:
            try:
                documents[name] = load_json_strict(files[f"{name}.json"])
            except JsonError as error:
                problem = f"出力が JSON として読めません（{error}）"
            else:
                if not isinstance(documents[name], dict) or documents[name].get("schema") != SCHEMA:
                    problem = f"出力の schema が {SCHEMA} ではありません"
        if problem:
            return Inspection({"status": UNAVAILABLE, "queries": queries,
                               "message": f"kirimasim inspect（{name}）が使えません: {problem}。"
                                          "計画と設計の照合をせずに続けます"}, files)

    source = "kirimasim inspect の出力"
    simulated_tree = _tree(documents["simulation"], plan.instance, f"{source}（simulation）")
    alone_tree = _tree(documents["dut"], plan.formal_top, f"{source}（dut）")
    simulated, alone = simulated_tree[""], alone_tree[""]
    if plan.formal_sources:
        root_file = _file(alone, work)
        if root_file is None or root_file.resolve() != plan.formal_source.path.resolve():
            raise InputError(plan.display, "formal.source", "親モジュールの定義を確認できません（kirimasim inspect）")
        known = {s.path.resolve() for s in plan.formal_sources}
        for name, node in alone_tree.items():
            left = _file(simulated_tree.get(name, {}), run.directory or work)
            right = _file(node, work)
            if left is None or right is None or left.resolve() != right.resolve() or right.resolve() not in known:
                raise InputError(plan.display, "formal.sources",
                                 f"{name or plan.formal_top} の定義元が一致しません（kirimasim inspect）")
    if simulated.get("definition") != plan.formal_top:
        raise InputError(plan.display, "formal.top",
                         f"simulation.instance {plan.instance} は {simulated.get('definition')!r} のインスタンスで、"
                         f"formal.top {plan.formal_top!r} と違います（kirimasim inspect）")
    if not _same_file(simulated, alone, run.directory):
        raise InputError(plan.display, "formal.source",
                         f"{plan.formal_top} の定義は {simulated['location']['file']} にあり、formal.source "
                         f"{plan.formal_source.text} ではありません（kirimasim inspect）")
    inputs, ports = _ports(plan, simulated)
    bound, structure = _hierarchy(simulated_tree, alone_tree, run.directory)
    differences = [_qualified(path, name) for path in sorted(set(simulated_tree) & set(alone_tree))
                   for name in _parameter_differences(simulated_tree[path], alone_tree[path])]
    unsupported = None
    if ports:
        unsupported = (PORT_NOT_SUPPORTED,
                       f"DUT に UNR が駆動できないポート {', '.join(ports)} があります（inout、ref、interface、"
                       "名前のないポートと、1つの packed な整数型でない入力は対象外です。kirimasim inspect）")
    elif structure:
        unsupported = (HIERARCHY_DIFFERS,
                       f"シミュレーションの DUT の階層が DUT 単独と違います（{'、'.join(structure)}）。検証器と再生は"
                       "DUT 単独を展開するので、別のモデルになります（kirimasim inspect）")
    if differences and plan.parameter_overrides is not None:
        raise InputError(plan.display, "formal.parameter_overrides",
                         f"上書きなし（{{}}）と申告していますが、シミュレーションのインスタンスのパラメーター "
                         f"{', '.join(differences)} が DUT 単独の値と違います（kirimasim inspect）")
    if differences and unsupported is None:
        unsupported = (PARAMETERS_OVERRIDDEN,
                       f"シミュレーションのインスタンスはパラメーター {', '.join(differences)} を DUT 単独と違う値で"
                       "使っています。検証器と再生は DUT を既定の値で展開するので、別のモデルになります（kirimasim inspect）")
    record = {
        "status": CHECKED,
        "queries": queries,
        "instance": plan.instance,
        "definition": simulated.get("definition"),
        "inputs": [{"name": n, "width": w} for n, w in inputs.items()],
        "hierarchy": {"instances": sorted(simulated_tree), "bound": bound, "differences": structure},
        "parameters": {
            "names": [_qualified(path, p.get("name")) for path in sorted(simulated_tree) if path not in bound
                      for p in simulated_tree[path]["parameters"]],
            "overridden": [_qualified(path, p.get("name")) for path in sorted(simulated_tree) if path not in bound
                           for p in simulated_tree[path]["parameters"] if p.get("override") != "none"],
            "differences": differences,
        },
        "message": "シミュレーションのインスタンスとその下の階層の定義、クロック、入力の名前と幅、パラメーターの値を"
                   "計画と DUT 単独の展開に照らしました",
    }
    defaults = _defaults(simulated)
    aliases = _input_aliases(alone, inputs)
    return Inspection(record, files, unsupported, parameters_confirmed=not differences and not structure,
                      bound=tuple(bound), defaults=defaults if defaults == _defaults(alone) else None,
                      modules={path: item["definition"] for path, item in alone_tree.items()
                               if isinstance(item.get("definition"), str)},
                      input_aliases=aliases if aliases == _input_aliases(simulated, inputs) else ())


def _input_aliases(instance: dict[str, Any], inputs: dict[str, int]) -> tuple[tuple[str, str], ...]:
    aliases = []
    for port in instance["ports"]:
        name, kind = port.get("name"), port.get("type")
        if (port.get("direction") != "input" or not isinstance(name, str) or name not in inputs
                or not isinstance(kind, dict) or port.get("size") != inputs[name]):
            continue
        alias = kind.get("typedef")
        if isinstance(alias, str) and IDENTIFIER.fullmatch(alias):
            aliases.append((name, alias))
    return tuple(sorted(aliases))


def _defaults(instance: dict[str, Any]) -> dict[str, str] | None:
    """A same-value override can still change the type of an untyped parameter."""
    found: dict[str, str] = {}
    for param in instance["parameters"]:
        if param.get("local") is True:
            continue
        name, value = param.get("name"), param.get("value")
        if (not isinstance(name, str) or name in found or param.get("local") is not False
                or param.get("override") != "none" or param.get("kind") != "value"
                or param.get("constType") != "integral" or not isinstance(value, dict)
                or not isinstance(value.get("bin"), str)):
            return None
        found[name] = value["bin"]
    return found


def _tree(document: dict[str, Any], root: str, source: str) -> dict[str, dict[str, Any]]:
    """The instance at ``root`` and every instance below it, by path relative to ``root`` ("" for itself)."""
    instances = document.get("instances")
    if not isinstance(instances, list) or not all(isinstance(i, dict) for i in instances):
        raise InputError(source, "instances", "オブジェクトの配列ではありません")
    tree: dict[str, dict[str, Any]] = {}
    for instance in instances:
        path = instance.get("path")
        if path == root:
            relative = ""
        elif isinstance(path, str) and path.startswith(root + "."):
            relative = path[len(root) + 1:]
        else:
            continue
        if relative in tree:
            raise InputError(source, "instances", f"{path} が2回あります")
        for key in ("ports", "parameters"):
            if not isinstance(instance.get(key), list) or not all(isinstance(x, dict) for x in instance[key]):
                raise InputError(source, key, f"{path} の {key} がオブジェクトの配列ではありません")
        tree[relative] = instance
    if "" not in tree:
        raise InputError(source, "instances", f"{root} のインスタンスがありません")
    if tree[""].get("kind") != "module":
        raise InputError(source, "instances", f"{root} は module ではありません（{tree[''].get('kind')!r}）")
    return tree


def _file(instance: dict[str, Any], directory: Path | None) -> Path | None:
    location = instance.get("location")
    if not isinstance(location, dict) or not isinstance(location.get("file"), str):
        return None
    path = Path(location["file"])
    if not path.is_absolute():
        if directory is None:
            return None  # The run's directory is unknown; the file name alone proves nothing (IN-02.2).
        path = directory / path
    return path


def _same_file(simulated: dict[str, Any], alone: dict[str, Any], directory: Path | None) -> bool:
    """Whether both definitions come from the same file, when inspect names both files."""
    left, right = _file(simulated, directory), _file(alone, None)
    if left is None or right is None:
        return True
    return left.exists() and right.exists() and os.path.samefile(left, right)


def _hierarchy(simulated: dict[str, dict[str, Any]], alone: dict[str, dict[str, Any]],
               directory: Path | None) -> tuple[list[str], list[str]]:
    """The testbench binds that only observe, and the differences between the two hierarchies."""
    bound: list[str] = []
    differences: list[str] = []
    for path in sorted(set(simulated) - set(alone)):
        if any(path.startswith(b + ".") for b in bound):
            continue  # Inside an observing bind.
        instance = simulated[path]
        if "bind" in instance and all(p.get("kind") == "data" and p.get("direction") == "input"
                                      for p in instance["ports"]):
            bound.append(path)
        elif "bind" in instance:
            differences.append(f"{path} は入力以外のポートを持つ bind（{instance.get('definition')}）")
        else:
            differences.append(f"{path} は DUT 単独にない")
    differences += [f"{path} はシミュレーションにない" for path in sorted(set(alone) - set(simulated))]
    for path in sorted(set(simulated) & set(alone)):
        if path and simulated[path].get("definition") != alone[path].get("definition"):
            differences.append(f"{path} の定義が {simulated[path].get('definition')} で、"
                               f"DUT 単独は {alone[path].get('definition')}")
        elif path and not _same_file(simulated[path], alone[path], directory):
            differences.append(f"{path} の定義のファイルが違う")
    return bound, differences


def _qualified(path: str, name: Any) -> str:
    return f"{path}.{name}" if path else str(name)


def _ports(plan: Plan, instance: dict[str, Any]) -> tuple[dict[str, int], list[str]]:
    """Check the clock and formal.inputs (exit 2); return the inputs and the ports UNR cannot drive."""
    inputs: dict[str, int] = {}
    clock = None
    unsupported = []
    undrivable = set()  # Named inputs UNR cannot drive: PORT_NOT_SUPPORTED says so, not formal.inputs.
    for port in instance["ports"]:
        name = port.get("name")
        direction = port.get("direction")
        if port.get("kind") != "data" or not isinstance(name, str) or direction not in ("input", "output"):
            unsupported.append(f"{name or '#' + str(port.get('index'))}（{port.get('kind')} {direction}）")
            continue
        if direction != "input":
            continue
        size = port.get("size")
        kind = port.get("type") if isinstance(port.get("type"), dict) else {}
        # One packed integral value: a size, a state domain (integral types only) and no unpacked dimension.
        if type(size) is not int or size < 1 or "fourState" not in kind or kind.get("unpacked"):
            unsupported.append(f"{name}（{kind.get('text', '型が分かりません')}）")
            undrivable.add(name)
        elif name == plan.clock:
            clock = size
        else:
            inputs[name] = size
    if clock != 1:
        raise InputError(plan.display, "formal.clock",
                         f"{plan.clock} は DUT の1ビットの入力ポートではありません（kirimasim inspect）")
    planned = {i.name: i.width for i in plan.inputs if i.name not in undrivable}
    if planned != inputs:
        problems = [f"{n} がない" for n in sorted(set(inputs) - set(planned))]
        problems += [f"{n} は DUT の入力ではない" for n in sorted(set(planned) - set(inputs))]
        problems += [f"{n} の幅が {planned[n]} で、DUT は {inputs[n]}" for n in sorted(set(planned) & set(inputs))
                     if planned[n] != inputs[n]]
        raise InputError(plan.display, "formal.inputs",
                         f"DUT の入力ポートと合いません（{'、'.join(problems)}。kirimasim inspect）")
    return inputs, unsupported


def _parameter_differences(simulated: dict[str, Any], alone: dict[str, Any]) -> list[str]:
    """Parameters whose kind, type or value differ between the instance and the DUT alone."""
    def identity(parameter: dict[str, Any]) -> Any:
        # valueHex (kirimasim 0.7.0): the bytes of a string that is not UTF-8. Its value alone can equal another's.
        return {k: parameter.get(k) for k in ("kind", "local", "type", "constType", "value", "valueHex")}
    left = {p.get("name"): identity(p) for p in simulated["parameters"]}
    right = {p.get("name"): identity(p) for p in alone["parameters"]}
    return sorted(str(n) for n in set(left) | set(right) if left.get(n) != right.get(n))
