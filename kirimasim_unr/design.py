"""Cross-check the plan with ``kirimasim inspect`` (kirimasim P8 M1, INTROSPECTION_SPEC).

Two queries: the simulated DUT instance (the original run's top and
sources), and the DUT elaborated alone from ``formal.source`` with
``formal.top`` as its top, which is what the checkers and the replay see.

- The instance is a module whose definition is ``formal.top``, defined in
  ``formal.source``. Otherwise the plan names another design (exit 2).
- The clock is a one-bit input, and the other inputs are ``formal.inputs``
  by name and width (exit 2 when not: spec decision D1).
- Every parameter of the instance has the value it has in the DUT alone.
  Otherwise the search and the replay check another model: the points are
  UNSUPPORTED (PARAMETERS_OVERRIDDEN), and a plan that declared no
  override (``formal.parameter_overrides: {}``) is wrong (exit 2). When
  they agree, the parameters are confirmed (requirement K2), even without
  the declaration.
- Ports UNR cannot drive (inout, ref, interface, unnamed) make the points
  UNSUPPORTED (PORT_NOT_SUPPORTED).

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
from .plan import Plan

SCHEMA = "kirimasim.introspect/1"
TIMEOUT_S = 120
CHECKED = "CHECKED"
UNAVAILABLE = "UNAVAILABLE"
PORT_NOT_SUPPORTED = "PORT_NOT_SUPPORTED"
PARAMETERS_OVERRIDDEN = "PARAMETERS_OVERRIDDEN"


@dataclass
class Inspection:
    record: dict[str, Any]
    files: dict[str, bytes] = field(default_factory=dict)  # Evidence, by file name.
    unsupported: tuple[str, str] | None = None  # (reason, message) for every point to search.
    parameters_confirmed: bool = False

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
    calls = {
        # The simulated instance, as the original run elaborated it.
        "simulation": ([f"--top={plan.top}", *run.sources, f"--instance={plan.instance}"],
                       [f"--top={plan.top}", *run.sources, f"--instance={plan.instance}"], run.directory),
        # The DUT alone, as the checkers and the replay elaborate it.
        "dut": ([f"--top={plan.formal_top}", str(plan.formal_source.path), f"--instance={plan.formal_top}"],
                [f"--top={plan.formal_top}", plan.formal_source.text, f"--instance={plan.formal_top}"], None),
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
    simulated = _instance(documents["simulation"], plan.instance, f"{source}（simulation）")
    alone = _instance(documents["dut"], plan.formal_top, f"{source}（dut）")
    if simulated.get("definition") != plan.formal_top:
        raise InputError(plan.display, "formal.top",
                         f"simulation.instance {plan.instance} は {simulated.get('definition')!r} のインスタンスで、"
                         f"formal.top {plan.formal_top!r} と違います（kirimasim inspect）")
    _same_definition_file(plan, simulated, run)
    ports = _ports(plan, simulated)
    unsupported = None
    if ports:
        unsupported = (PORT_NOT_SUPPORTED,
                       f"DUT に UNR が駆動できないポート {', '.join(ports)} があります（inout、ref、interface、"
                       "名前のないポートは対象外です。kirimasim inspect）")
    differences = _parameter_differences(simulated, alone)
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
        "inputs": [{"name": p["name"], "width": p["size"]} for p in simulated.get("ports", [])
                   if p.get("kind") == "data" and p.get("direction") == "input" and p.get("name") != plan.clock],
        "parameters": {
            "names": [p.get("name") for p in simulated.get("parameters", [])],
            "overridden": [p.get("name") for p in simulated.get("parameters", []) if p.get("override") != "none"],
            "differences": differences,
        },
        "message": "シミュレーションのインスタンスの定義、クロック、入力の名前と幅、パラメーターの値を計画と DUT 単独の"
                   "展開に照らしました",
    }
    return Inspection(record, files, unsupported, parameters_confirmed=not differences)


def _instance(document: dict[str, Any], path: str, source: str) -> dict[str, Any]:
    instances = document.get("instances")
    if not isinstance(instances, list):
        raise InputError(source, "instances", "配列ではありません")
    found = [i for i in instances if isinstance(i, dict) and i.get("path") == path]
    if len(found) != 1:
        raise InputError(source, "instances", f"{path} のインスタンスが {len(found)} 個あります（1個のはずです）")
    instance = found[0]
    if instance.get("kind") != "module":
        raise InputError(source, "instances", f"{path} は module ではありません（{instance.get('kind')!r}）")
    for key in ("ports", "parameters"):
        if not isinstance(instance.get(key), list) or not all(isinstance(x, dict) for x in instance[key]):
            raise InputError(source, key, f"{path} の {key} がオブジェクトの配列ではありません")
    return instance


def _same_definition_file(plan: Plan, instance: dict[str, Any], run: SimulationRun) -> None:
    """The definition comes from formal.source, when inspect names its file."""
    location = instance.get("location")
    if not isinstance(location, dict) or not isinstance(location.get("file"), str):
        return
    path = Path(location["file"])
    if not path.is_absolute():
        if run.directory is None:
            return  # The run's directory is unknown; the file name alone proves nothing (IN-02.2).
        path = run.directory / path
    if not path.exists() or not os.path.samefile(path, plan.formal_source.path):
        raise InputError(plan.display, "formal.source",
                         f"{plan.formal_top} の定義は {location['file']} にあり、formal.source "
                         f"{plan.formal_source.text} ではありません（kirimasim inspect）")


def _ports(plan: Plan, instance: dict[str, Any]) -> list[str]:
    """Check the clock and formal.inputs (exit 2); return the ports UNR cannot drive."""
    inputs: dict[str, int] = {}
    clock = None
    unsupported = []
    for port in instance["ports"]:
        name = port.get("name")
        direction = port.get("direction")
        if port.get("kind") != "data" or not isinstance(name, str) or direction not in ("input", "output"):
            unsupported.append(f"{name or '#' + str(port.get('index'))}（{port.get('kind')} {direction}）")
            continue
        if direction != "input":
            continue
        size = port.get("size")
        if name == plan.clock:
            clock = size
        elif type(size) is int:
            inputs[name] = size
        else:
            unsupported.append(f"{name}（幅が分かりません）")
    if clock != 1:
        raise InputError(plan.display, "formal.clock",
                         f"{plan.clock} は DUT の1ビットの入力ポートではありません（kirimasim inspect）")
    planned = {i.name: i.width for i in plan.inputs}
    if planned != inputs:
        problems = [f"{n} がない" for n in sorted(set(inputs) - set(planned))]
        problems += [f"{n} は DUT の入力ではない" for n in sorted(set(planned) - set(inputs))]
        problems += [f"{n} の幅が {planned[n]} で、DUT は {inputs[n]}" for n in sorted(set(planned) & set(inputs))
                     if planned[n] != inputs[n]]
        raise InputError(plan.display, "formal.inputs",
                         f"DUT の入力ポートと合いません（{'、'.join(problems)}。kirimasim inspect）")
    return unsupported


def _parameter_differences(simulated: dict[str, Any], alone: dict[str, Any]) -> list[str]:
    """Parameters whose kind, type or value differ between the instance and the DUT alone."""
    def identity(parameter: dict[str, Any]) -> Any:
        return {k: parameter.get(k) for k in ("kind", "local", "type", "constType", "value")}
    left = {p.get("name"): identity(p) for p in simulated["parameters"]}
    right = {p.get("name"): identity(p) for p in alone["parameters"]}
    return sorted(str(n) for n in set(left) | set(right) if left.get(n) != right.get(n))
