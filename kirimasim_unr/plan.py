"""Reading and checking a verification plan (spec IN-01)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import predicate
from .errors import InputError
from .jsonutil import (
    U32,
    U64,
    digest,
    join,
    load_json,
    require_list,
    require_object,
    require_text,
    require_uint,
    sha256_hex,
)

PLAN_SCHEMA = "kirimasim-unr.plan/1"

# Kinds of measurement points that a plan may select. Only cover-property is
# analysed; the others are recognised so that selecting them reports
# UNSUPPORTED instead of an unknown item (acceptance test S06).
DIRECTIVE_KINDS = ("cover-property", "cover-sequence")
BIN_KINDS = ("coverpoint-bin", "cross-bin", "coverpoint-default-bin")
# The original string form of code_targets selects a statement or toggle table.
TABLE_KINDS = ("line", "branch", "toggle")
CODE_KINDS = TABLE_KINDS + ("expression", "fsm")
# A toggle point's direction and bit offset from the least significant bit (kirimasim P12 M3).
TOGGLE_ARM = re.compile(r"(rise|fall)@(0|[1-9][0-9]*)\Z")
TERM = re.compile(r"0|[1-9][0-9]*")
EXPRESSION_ARM = re.compile(rf"(true|false|true-masked|false-masked|skipped|unknown)@({TERM.pattern})")
STATE_ARM = re.compile(rf"state@({TERM.pattern}|other|unknown)|arc@other")
ARC_ARM = re.compile(rf"arc@({TERM.pattern})-({TERM.pattern})")


def fsm_arm(arm: str) -> bool:
    """A state or a directed transition between distinct unsigned values (M5)."""
    arc = ARC_ARM.fullmatch(arm)
    return bool(STATE_ARM.fullmatch(arm) or (arc and arc[1] != arc[2]))


TARGET_KINDS = DIRECTIVE_KINDS + BIN_KINDS + CODE_KINDS
SUPPORTED_KIND = "cover-property"

BACKENDS = ("informal", "native")
# Native induction is an optional second check of a certified result.
PROOF_ROUTES = ("certificate", "induction")
ASSUMPTION_ROLES = ("reset", "environment")

IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
INDEX = r"\[(?:0|-?[1-9][0-9]{0,9})\]"
# A property by its path in the DUT: its label after the generate blocks (and instances) around it, counts[2].cp.
PROPERTY = re.compile(rf"(?:{IDENTIFIER.pattern}(?:{INDEX})?\.)*{IDENTIFIER.pattern}")
TARGET_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*")
# U1c drives multi-bit inputs (the fork alone). The bound only keeps testbenches finite.
MAX_INPUT_WIDTH = 65536
HIERARCHY_SEGMENT = re.compile(r"[^\s.]+")


def instance_id(value: Any, src: str, field_name: str) -> tuple[int, ...]:
    """A functional-1 construction site and construction number, not a hierarchy."""
    items = require_list(value, src, field_name)
    if len(items) != 5:
        raise InputError(src, field_name, "5要素のインスタンス ID ではありません")
    limits = (U32, U32, U32, U32, U64)
    return tuple(require_uint(n, src, f"{field_name}[{k}]", limit=limits[k]) for k, n in enumerate(items))


@dataclass(frozen=True)
class BinRef:
    instance: tuple[int, ...]
    point: int
    index: int
    label: str
    name: str
    at_least: int

    @property
    def key(self) -> tuple[tuple[int, ...], int, int]:
        return self.instance, self.point, self.index

    def record(self) -> dict[str, Any]:
        return {"instance": list(self.instance), "point": self.point, "index": self.index,
                "label": self.label, "name": self.name, "at_least": self.at_least}


def _bin(value: Any, src: str, field: str) -> BinRef:
    require_object(value, src, field, ("instance", "point", "index", "label", "name", "at_least"))
    return BinRef(instance_id(value["instance"], src, join(field, "instance")),
                  require_uint(value["point"], src, join(field, "point"), limit=U32),
                  require_uint(value["index"], src, join(field, "index"), limit=U32),
                  require_text(value["label"], src, join(field, "label")),
                  require_text(value["name"], src, join(field, "name")),
                  require_uint(value["at_least"], src, join(field, "at_least"), minimum=1, limit=U32))


@dataclass(frozen=True)
class Target:
    index: int
    id: str
    kind: str
    name: str
    source: tuple[int, int, int]
    label: str | None             # The cover's label, by its path in the DUT; None for a code point.
    ordinal: int | None = None    # Code points: the number within kind, instance and source.
    arm: str | None = None        # Code points: "" for a line, true/false, a case item, rise@0 ...
    bin_ref: BinRef | None = None


@dataclass(frozen=True)
class BinSearch:
    """U5. Explicit hints for the checker. The original covergroup decides the hits."""

    stimulus_width: int
    conditions: dict[str, tuple[tuple[str, int], ...]]
    crosses: dict[str, tuple[str, ...]]

    def terms(self, target_id: str) -> tuple[tuple[str, int], ...]:
        # Keep both terms even for a contradictory cross (q and !q).
        return tuple(term for key in self.crosses.get(target_id, (target_id,)) for term in self.conditions[key])


@dataclass(frozen=True)
class FormalInput:
    name: str
    width: int


@dataclass(frozen=True)
class NativeBudget:
    """N1. An empty object requests details with the checker's usual limits."""

    query_timeout_ms: int = 3000
    total_timeout_s: int | None = None
    antecedents: bool = False

    def record(self) -> dict[str, int | None]:
        return {"query_timeout_ms": self.query_timeout_ms, "total_timeout_s": self.total_timeout_s}

    def arguments(self) -> list[str]:
        # --antecedents implies --details and shares the main run's limits.
        args = ["--antecedents" if self.antecedents else "--details", "--query-timeout-ms", str(self.query_timeout_ms)]
        if self.total_timeout_s is not None:
            args += ["--total-timeout-s", str(self.total_timeout_s)]
        return args


@dataclass(frozen=True)
class Proof:
    """The plan's ``proof`` section (U2b): which routes, and the shell's time limit."""

    routes: tuple[str, ...]
    timeout_s: int
    invariants: dict[str, str] = field(default_factory=dict)
    import_invariants: bool = False


@dataclass(frozen=True)
class PlanFile:
    """A file named by the plan: the text as written and the resolved path."""

    text: str
    path: Path


@dataclass(frozen=True)
class Plan:
    display: str
    path: Path
    sha256: str
    data: dict[str, Any]
    result: PlanFile
    coverage: PlanFile
    top: str
    instance: str
    sources: tuple[PlanFile, ...]
    formal_top: str
    formal_source: PlanFile
    clock: str
    edge: str
    initial: str
    inputs: tuple[FormalInput, ...]
    assumptions: tuple[str, ...]
    depth: int
    timeout_s: int
    backends: tuple[str, ...]
    targets: tuple[Target, ...]
    # U2b. Roles of the assumptions, required covers, the declared parameter
    # overrides of the simulation instance (None when not declared) and the proof.
    assumption_roles: dict[str, str]
    required: tuple[str, ...]
    parameter_overrides: dict[str, int] | None
    proof: Proof | None
    # U3b. The table of generated targets for the code points (spec section 7), or None.
    code_targets: PlanFile | None = None
    # U3c. More runs of the same design (result, coverage) on which the table's counts are compared.
    code_target_runs: tuple[tuple[PlanFile, PlanFile], ...] = ()
    # K1: optional snapshot of the producer's name table when the plan was written.
    # The order of simulation.sources (the command line) has no relation to this table.
    source_names: tuple[str, ...] | None = None
    native_budget: NativeBudget | None = None
    code_target_kind: str | None = None
    bin_search: BinSearch | None = None
    # Opt in explicitly. formal.source still identifies the file containing the top.
    formal_sources: tuple[PlanFile, ...] = ()
    compilation: str | None = None

    @property
    def top_index(self) -> int:
        return self.formal_sources.index(self.formal_source) if self.formal_sources else 0

    @property
    def source_layout(self) -> dict[str, Any]:
        if not self.formal_sources:
            return {}
        return {"compilation": self.compilation, "paths": [s.text for s in self.formal_sources],
                "top_index": self.top_index}

    def environment(self) -> tuple[str, ...]:
        return tuple(a for a in self.assumptions if self.assumption_roles.get(a) == "environment")

    @property
    def canonical_sha256(self) -> str:
        """The hash of the plan content, independent of formatting."""
        return digest(self.data)


def load_plan(path_text: str) -> Plan:
    """Read the plan at ``path_text`` (relative to the current directory)."""
    display = f"計画 {path_text}"
    path = Path(os.path.abspath(path_text))
    try:
        data_bytes = path.read_bytes()
    except FileNotFoundError:
        raise InputError(display, None, "ファイルがありません") from None
    except IsADirectoryError:
        raise InputError(display, None, "ファイルではありません") from None
    except OSError as error:
        raise InputError(display, None, f"読めません（{error.strerror}）") from None
    data = load_json(data_bytes, display)
    return _check_plan(display, path, sha256_hex(data_bytes), data)


def _check_plan(display: str, path: Path, sha: str, data: Any) -> Plan:
    require_object(data, display, None, ("schema", "simulation", "formal", "targets"),
                   ("proof", "code_targets", "code_target_runs", "bin_search"))
    if data["schema"] != PLAN_SCHEMA:
        raise InputError(
            display, "schema", f"未知の版 {data['schema']!r} です（{PLAN_SCHEMA} だけを受理します）"
        )
    base = path.parent

    sim = require_object(
        data["simulation"], display, "simulation", ("result", "coverage", "top", "instance", "sources"),
        ("source_names",)
    )
    names = (source_names(sim["source_names"], display, "simulation.source_names")
             if "source_names" in sim else None)
    result = _plan_file(sim["result"], display, "simulation.result", base)
    coverage = _plan_file(sim["coverage"], display, "simulation.coverage", base)
    top = _identifier(sim["top"], display, "simulation.top")
    instance = _hierarchy(sim["instance"], display, "simulation.instance")
    if instance != top and not instance.startswith(top + "."):
        raise InputError(display, "simulation.instance", f"トップ {top!r} の下の階層名ではありません")
    source_list = require_list(sim["sources"], display, "simulation.sources")
    if not source_list:
        raise InputError(display, "simulation.sources", "空です")
    sources = tuple(
        _plan_file(item, display, f"simulation.sources[{i}]", base) for i, item in enumerate(source_list)
    )
    _check_distinct(display, [("simulation.result", result), ("simulation.coverage", coverage)]
                    + [(f"simulation.sources[{i}]", s) for i, s in enumerate(sources)])

    formal = require_object(
        data["formal"],
        display,
        "formal",
        ("top", "source", "clock", "edge", "initial", "inputs", "assumptions", "depth", "backends",
         "timeout_s"),
        ("assumption_roles", "required", "parameter_overrides", "native_budget", "native_antecedents",
         "sources", "compilation"),
    )
    formal_top = _identifier(formal["top"], display, "formal.top")
    formal_source = _plan_file(formal["source"], display, "formal.source", base)
    if not any(os.path.samefile(formal_source.path, s.path) for s in sources):
        raise InputError(display, "formal.source", "simulation.sources に含まれる DUT のファイルではありません")
    formal_sources: tuple[PlanFile, ...] = ()
    compilation = formal.get("compilation")
    if "sources" in formal or "compilation" in formal:
        ordered = require_list(formal.get("sources"), display, "formal.sources")
        if compilation not in ("file-units", "single-unit"):
            raise InputError(display, "formal.compilation", "file-units か single-unit を指定してください")
        formal_sources = sources[:len(ordered)]
        if len(ordered) < 2 or ordered != [s.text for s in formal_sources]:
            raise InputError(display, "formal.sources", "simulation.sources の先頭から同じ順で DUT の2ファイル以上が必要です")
        if formal_source not in formal_sources:
            raise InputError(display, "formal.source", "formal.sources に親モジュールのファイルが必要です")
        if any(s.text.startswith(("-", "+", "@")) for s in formal_sources):
            raise InputError(display, "formal.sources", "オプションと区別できるパスを指定してください")
    clock = _fixed(formal["clock"], display, "formal.clock", "clk")
    edge = _fixed(formal["edge"], display, "formal.edge", "posedge")
    initial = _fixed(formal["initial"], display, "formal.initial", "declared_or_free")
    inputs = _inputs(formal["inputs"], display, clock)
    assumptions = _assumptions(formal["assumptions"], display)
    depth = require_uint(formal["depth"], display, "formal.depth", limit=256, minimum=2)
    timeout_s = require_uint(formal["timeout_s"], display, "formal.timeout_s", limit=U64, minimum=1)
    backends = _backends(formal["backends"], display)
    native_budget = None
    antecedents = formal.get("native_antecedents", False)
    if type(antecedents) is not bool:
        raise InputError(display, "formal.native_antecedents", "真偽値を指定してください")
    if "native_budget" in formal or antecedents:
        if "native" not in backends:
            where = "formal.native_antecedents" if antecedents else "formal.native_budget"
            raise InputError(display, where, "探索の backends に native が必要です")
        where = "formal.native_budget"
        limits = require_object(formal.get("native_budget", {}), display, where, (), ("query_timeout_ms", "total_timeout_s"))
        values = {k: require_uint(v, display, f"{where}.{k}", minimum=1, limit=2**31 - 1) for k, v in limits.items()}
        native_budget = NativeBudget(antecedents=antecedents, **values)
    proof = _proof(data["proof"], display) if "proof" in data else None
    roles = _roles(formal.get("assumption_roles"), display, assumptions, proof is not None)
    required = _required(formal.get("required", []), display)
    if proof is not None and assumptions and not required:
        # Any assumption can be too strong, whatever its declared role (an `assume (!en)` called reset, a
        # reset held for ever): the required covers are what shows it (spec PR-01).
        raise InputError(display, "formal.required",
                         "仮定を使う証明には、仮定の下でも到達すべき必須の動作の cover が1つ以上要ります"
                         "（仕様 PR-01。役割によらず、強すぎる仮定を見つけるため）")
    overrides = _overrides(formal["parameter_overrides"], display) if "parameter_overrides" in formal else None

    targets = _targets(data["targets"], display, instance)
    bin_search = None
    if "bin_search" in data:
        if (proof is not None or "code_targets" in data or any(t.bin_ref is None for t in targets)):
            raise InputError(display, "bin_search", "探索専用です。bin を明記した対象だけを指定し、proof と code_targets は外してください")
        if not inputs:
            raise InputError(display, "formal.inputs", "+stim による bin の再生には入力が必要です")
        bin_search = _bin_search(data["bin_search"], display, targets, clock, depth, inputs)
    if proof is not None:
        unknown = proof.invariants.keys() - {t.id for t in targets}
        if unknown:
            raise InputError(display, "proof.invariants", f"計画の対象にない ID です（{sorted(unknown)}）")
    if names is not None:
        for target in targets:
            if target.source[0] >= len(names):
                raise InputError(display, f"targets[{target.index}].source[0]", "simulation.source_names の範囲外です")
    for target in targets:
        if target.bin_ref and (names is None or not names[target.source[0]]):
            raise InputError(display, f"targets[{target.index}].source", "bin の照合には simulation.source_names のファイル名が必要です")
    code_targets = None
    code_target_kind = None
    runs: list[tuple[PlanFile, PlanFile]] = []
    if "code_targets" in data:
        spec = data["code_targets"]
        if isinstance(spec, dict):
            require_object(spec, display, "code_targets", ("kind", "path"))
            if spec["kind"] not in ("expression", "fsm"):
                raise InputError(display, "code_targets.kind", "expression か fsm です")
            code_target_kind = spec["kind"]
            code_targets = _plan_file(spec["path"], display, "code_targets.path", base)
        else:
            code_targets = _plan_file(spec, display, "code_targets", base)
    if "code_target_runs" in data:
        if code_targets is None:
            raise InputError(display, "code_target_runs", "code_targets がない計画には書けません")
        items = require_list(data["code_target_runs"], display, "code_target_runs")
        for i, item in enumerate(items):
            where = f"code_target_runs[{i}]"
            require_object(item, display, where, ("result", "coverage"))
            runs.append((_plan_file(item["result"], display, f"{where}.result", base),
                         _plan_file(item["coverage"], display, f"{where}.coverage", base)))
    if code_targets is not None:
        _check_distinct(display, [("simulation.result", result), ("simulation.coverage", coverage),
                                  ("code_targets", code_targets)]
                        + [(f"simulation.sources[{i}]", s) for i, s in enumerate(sources)]
                        + [(f"code_target_runs[{i}].{name}", f) for i, pair in enumerate(runs)
                           for name, f in zip(("result", "coverage"), pair)])

    if formal_sources and (code_targets is None or code_target_kind or proof or assumptions or required
                           or any(t.kind not in ("line", "branch") or t.name != instance for t in targets)):
        raise InputError(display, "formal.sources",
                         "複数ファイルは親の行・分岐の code_targets による探索専用です。仮定・必須の cover・証明は扱えません")

    return Plan(
        display=display,
        path=path,
        sha256=sha,
        data=data,
        result=result,
        coverage=coverage,
        top=top,
        instance=instance,
        sources=sources,
        formal_top=formal_top,
        formal_source=formal_source,
        formal_sources=formal_sources,
        compilation=compilation,
        clock=clock,
        edge=edge,
        initial=initial,
        inputs=inputs,
        assumptions=assumptions,
        depth=depth,
        timeout_s=timeout_s,
        backends=backends,
        targets=targets,
        assumption_roles=roles,
        required=required,
        parameter_overrides=overrides,
        proof=proof,
        code_targets=code_targets,
        code_target_kind=code_target_kind,
        code_target_runs=tuple(runs),
        source_names=names,
        native_budget=native_budget,
        bin_search=bin_search,
    )


def _bin_search(value: Any, src: str, targets: tuple[Target, ...], clock: str, depth: int,
                inputs: tuple[FormalInput, ...]) -> BinSearch:
    field = "bin_search"
    require_object(value, src, field, ("sample", "stimulus_width", "conditions"), ("crosses",))
    _fixed(value["sample"], src, "bin_search.sample", "before_posedge")
    bits = sum(i.width for i in inputs)
    width = require_uint(value["stimulus_width"], src, "bin_search.stimulus_width",
                         minimum=depth * bits, limit=MAX_INPUT_WIDTH)
    if width % bits:
        raise InputError(src, "bin_search.stimulus_width", f"1サンプルの入力幅 {bits} の倍数にしてください")
    by_id = {t.id: t for t in targets}
    widths = {item.name: item.width for item in inputs}
    points = require_object(value["conditions"], src, "bin_search.conditions", (), allow_unknown=True)
    if not points:
        raise InputError(src, "bin_search.conditions", "探索する coverpoint の bin がありません")
    conditions = {}
    for key, terms in points.items():
        where = join("bin_search.conditions", key)
        if key not in by_id or by_id[key].kind != "coverpoint-bin":
            raise InputError(src, where, "計画の coverpoint-bin の ID ではありません")
        require_object(terms, src, where, (), allow_unknown=True)
        if not terms or clock in terms:
            raise InputError(src, where, "クロックを除く DUT の信号に対する条件を指定してください")
        checked = []
        for name, number in sorted(terms.items()):
            _identifier(name, src, where)
            limit = (1 << min(widths.get(name, 1), 64)) - 1
            checked.append((name, require_uint(number, src, join(where, name), limit=limit)))
        conditions[key] = tuple(checked)
    crosses = {}
    for key, members in require_object(value.get("crosses", {}), src, "bin_search.crosses", (),
                                       allow_unknown=True).items():
        where = join("bin_search.crosses", key)
        if key not in by_id or by_id[key].kind != "cross-bin":
            raise InputError(src, where, "計画の cross-bin の ID ではありません")
        cross = by_id[key]
        assert cross.bin_ref is not None
        require_list(members, src, where)
        if len(members) < 2 or any(type(m) is not str or m not in conditions for m in members):
            raise InputError(src, where, "conditions にある異なる coverpoint の bin を順に2個以上指定してください")
        refs = [by_id[m].bin_ref for m in members]
        if (any(by_id[m].name != cross.name for m in members)
                or any(ref.instance != cross.bin_ref.instance for ref in refs)
                or len({ref.point for ref in refs}) != len(refs)
                or cross.bin_ref.name != "<" + ",".join(ref.name for ref in refs) + ">"):
            raise InputError(src, where, "cross のインスタンス、項目または bin 名の並びと一致しません")
        crosses[key] = tuple(members)
    return BinSearch(width, conditions, crosses)


def source_names(value: Any, display: str, field: str) -> tuple[str, ...]:
    """K1 paths are relative names, never files to open. Empty means outside the coverage root."""
    entries = require_list(value, display, field)
    for i, entry in enumerate(entries):
        if not isinstance(entry, str) or "\0" in entry or (
                entry and any(part in ("", ".", "..") for part in entry.split("/"))):
            raise InputError(display, f"{field}[{i}]", "カバレッジのルートからの相対名か空文字列が必要です")
    return tuple(entries)


def _plan_file(value: Any, display: str, field: str, base: Path) -> PlanFile:
    text = require_text(value, display, field)
    if "\0" in text:
        raise InputError(display, field, "ファイル名に NUL があります")
    path = Path(os.path.abspath(base / text))
    if not path.exists():
        raise InputError(display, field, f"{text} がありません")
    if not path.is_file():
        raise InputError(display, field, f"{text} はファイルではありません")
    return PlanFile(text, path)


def _check_distinct(display: str, files: list[tuple[str, PlanFile]]) -> None:
    for i, (field, item) in enumerate(files):
        for other_field, other in files[:i]:
            if os.path.samefile(item.path, other.path):
                raise InputError(display, field, f"{other_field} と同じファイルです")


def _identifier(value: Any, display: str, field: str) -> str:
    text = require_text(value, display, field)
    if not IDENTIFIER.fullmatch(text):
        raise InputError(display, field, f"{text!r} は英字・数字・下線の名前ではありません")
    return text


def _property(value: Any, display: str, field: str) -> str:
    text = require_text(value, display, field)
    if not PROPERTY.fullmatch(text):
        raise InputError(display, field, f"{text!r} はラベルでも、generate ブロックの名前を前に付けたラベル"
                                         "（例 counts[2].cp）でもありません")
    return text


def _hierarchy(value: Any, display: str, field: str) -> str:
    text = require_text(value, display, field)
    if not all(HIERARCHY_SEGMENT.fullmatch(part) for part in text.split(".")):
        raise InputError(display, field, f"{text!r} は完全階層名ではありません")
    return text


def _fixed(value: Any, display: str, field: str, expected: str) -> str:
    text = require_text(value, display, field)
    if text != expected:
        raise InputError(display, field, f"初期版では {expected!r} だけを受理します（{text!r}）")
    return text


def _inputs(value: Any, display: str, clock: str) -> tuple[FormalInput, ...]:
    items = require_list(value, display, "formal.inputs")
    result: list[FormalInput] = []
    seen: set[str] = set()
    for i, item in enumerate(items):
        field = f"formal.inputs[{i}]"
        require_object(item, display, field, ("name", "width"))
        name = _identifier(item["name"], display, join(field, "name"))
        if name == clock:
            raise InputError(display, join(field, "name"), f"クロック {clock!r} と同じ名前です")
        if name in seen:
            raise InputError(display, join(field, "name"), f"入力 {name!r} が重複しています")
        seen.add(name)
        width = require_uint(item["width"], display, join(field, "width"), limit=MAX_INPUT_WIDTH)
        if width < 1:
            raise InputError(display, join(field, "width"), "幅は1以上でなければなりません")
        result.append(FormalInput(name, width))
    return tuple(result)


def _assumptions(value: Any, display: str) -> tuple[str, ...]:
    items = require_list(value, display, "formal.assumptions")
    labels: list[str] = []
    for i, item in enumerate(items):
        label = _property(item, display, f"formal.assumptions[{i}]")
        if label in labels:
            raise InputError(display, f"formal.assumptions[{i}]", f"仮定 {label!r} が重複しています")
        labels.append(label)
    return tuple(labels)


def _backends(value: Any, display: str) -> tuple[str, ...]:
    items = require_list(value, display, "formal.backends")
    if not items:
        raise InputError(display, "formal.backends", "空です")
    names: list[str] = []
    for i, item in enumerate(items):
        name = require_text(item, display, f"formal.backends[{i}]")
        if name not in BACKENDS:
            raise InputError(display, f"formal.backends[{i}]", f"未知の検証器 {name!r} です")
        if name in names:
            raise InputError(display, f"formal.backends[{i}]", f"検証器 {name!r} が重複しています")
        names.append(name)
    return tuple(names)


def _proof(value: Any, display: str) -> Proof:
    section = require_object(value, display, "proof", ("routes", "timeout_s"), ("invariants", "import_invariants"))
    items = require_list(section["routes"], display, "proof.routes")
    if not items:
        raise InputError(display, "proof.routes", "空です")
    routes: list[str] = []
    for i, item in enumerate(items):
        route = require_text(item, display, f"proof.routes[{i}]")
        if route not in PROOF_ROUTES:
            raise InputError(display, f"proof.routes[{i}]", f"未知の経路 {route!r} です")
        if route in routes:
            raise InputError(display, f"proof.routes[{i}]", f"経路 {route!r} が重複しています")
        routes.append(route)
    if "certificate" not in routes:
        raise InputError(display, "proof.routes", "induction は certificate と合わせて指定してください")
    invariants = require_object(section.get("invariants", {}), display, "proof.invariants", (), allow_unknown=True)
    if "invariants" in section and "induction" not in routes:
        raise InputError(display, "proof.invariants", "補助不変条件の検査には induction が必要です")
    for key, expression in invariants.items():
        text = require_text(expression, display, f"proof.invariants.{key}")
        try:
            predicate.normalize(text)
        except ValueError as error:
            raise InputError(display, f"proof.invariants.{key}", str(error)) from None
    timeout_s = require_uint(section["timeout_s"], display, "proof.timeout_s", limit=U32, minimum=1)
    derive = section.get("import_invariants", False)
    if "import_invariants" in section and ("induction" not in routes or type(derive) is not bool):
        raise InputError(display, "proof.import_invariants", "induction を指定して真偽値を与えてください")
    return Proof(tuple(routes), timeout_s, invariants, derive)


def _roles(value: Any, display: str, assumptions: tuple[str, ...], needed: bool) -> dict[str, str]:
    if value is None:
        if needed:
            raise InputError(display, "formal.assumption_roles",
                             "証明（proof）には、仮定ごとの役割（reset か environment）が要ります。仮定がなければ {} です")
        return {}
    roles = require_object(value, display, "formal.assumption_roles", (), allow_unknown=True)
    for label, role in roles.items():
        if label not in assumptions:
            raise InputError(display, join("formal.assumption_roles", label), "formal.assumptions にない仮定です")
        if role not in ASSUMPTION_ROLES:
            raise InputError(display, join("formal.assumption_roles", label),
                             f"役割 {role!r} は reset か environment ではありません")
    missing = [a for a in assumptions if a not in roles]
    if missing:
        raise InputError(display, "formal.assumption_roles", f"仮定 {', '.join(missing)} の役割がありません")
    return dict(roles)


def _required(value: Any, display: str) -> tuple[str, ...]:
    items = require_list(value, display, "formal.required")
    labels: list[str] = []
    for i, item in enumerate(items):
        label = _property(item, display, f"formal.required[{i}]")
        if label in labels:
            raise InputError(display, f"formal.required[{i}]", f"cover {label!r} が重複しています")
        labels.append(label)
    return tuple(labels)


def _overrides(value: Any, display: str) -> dict[str, int]:
    overrides = require_object(value, display, "formal.parameter_overrides", (), allow_unknown=True)
    if overrides:
        raise InputError(display, "formal.parameter_overrides",
                         "U2b はパラメーターを上書きしないインスタンスだけを扱います（{} だけを受理します）。"
                         "到達例の探索と再生が DUT の既定値で展開するためです")
    return {}


def _targets(value: Any, display: str, instance: str) -> tuple[Target, ...]:
    items = require_list(value, display, "targets")
    if not items:
        raise InputError(display, "targets", "対象が空です")
    targets: list[Target] = []
    ids: set[str] = set()
    points: set[tuple[Any, ...]] = set()
    for i, item in enumerate(items):
        field = f"targets[{i}]"
        if type(item) is dict and item.get("kind") in CODE_KINDS:
            required: tuple[str, ...] = ("id", "kind", "name", "source", "ordinal", "arm")
        elif type(item) is dict and item.get("kind") in BIN_KINDS and "bin" in item:
            required = ("id", "kind", "name", "source", "bin")
        else:
            required = ("id", "kind", "name", "source", "label")
        require_object(item, display, field, required)
        target_id = require_text(item["id"], display, join(field, "id"))
        if not TARGET_ID.fullmatch(target_id):
            raise InputError(display, join(field, "id"), f"{target_id!r} は ID に使えません")
        if target_id in ids:
            raise InputError(display, join(field, "id"), f"ID {target_id!r} が重複しています")
        ids.add(target_id)
        kind = require_text(item["kind"], display, join(field, "kind"))
        if kind not in TARGET_KINDS:
            raise InputError(display, join(field, "kind"), f"未知の種類 {kind!r} です")
        name = _hierarchy(item["name"], display, join(field, "name"))
        label = ordinal = arm = None
        bin_ref = None
        if kind in CODE_KINDS:
            # A code point names its instance: the DUT instance or one below it (IN-04).
            if name != instance and not name.startswith(instance + "."):
                raise InputError(display, join(field, "name"),
                                 f"simulation.instance {instance!r} か、その下のインスタンスではありません")
            ordinal = require_uint(item["ordinal"], display, join(field, "ordinal"), limit=U32)
            arm = item["arm"]
            if type(arm) is not str:
                raise InputError(display, join(field, "arm"), "文字列ではありません")
            if kind == "line" and arm:
                raise InputError(display, join(field, "arm"), "line の arm は空文字列です")
            if kind == "toggle" and arm and not TOGGLE_ARM.match(arm):
                # Empty selects a declaration kirimasim does not measure (a real, a string ...).
                raise InputError(display, join(field, "arm"),
                                 "toggle の arm は rise@<ビット> か fall@<ビット>（未計測の宣言なら空）です")
            if kind == "expression" and arm and not (EXPRESSION_ARM.fullmatch(arm) or TERM.fullmatch(arm)):
                raise InputError(display, join(field, "arm"), "expression の arm が不正です（例 true@0、skipped@1）")
            if kind == "fsm" and arm and not fsm_arm(arm):
                raise InputError(display, join(field, "arm"), "fsm の arm が不正です（例 state@0、arc@0-1）")
        elif kind in BIN_KINDS and "bin" in item:
            bin_ref = _bin(item["bin"], display, join(field, "bin"))
        else:
            label = _property(item["label"], display, join(field, "label"))
            if name != f"{instance}.{label}":
                raise InputError(
                    display, join(field, "name"),
                    f"simulation.instance {instance!r} とラベル {label!r} から作る名前と一致しません",
                )
        source_items = require_list(item["source"], display, join(field, "source"))
        if len(source_items) != 3:
            raise InputError(display, join(field, "source"), "ファイル番号・行・列の3整数ではありません")
        source = tuple(
            require_uint(n, display, f"{field}.source[{k}]", limit=U32) for k, n in enumerate(source_items)
        )
        # A code point is matched without its file number (IN-04), so the file number cannot make it another.
        point = (kind, name) if ordinal is None else (kind, name, source[1:], ordinal)
        if bin_ref:
            point = ("bin", *bin_ref.key)
        if point in points:
            raise InputError(display, field, f"同じ測定点 {kind} {name} を二重に選択しています")
        points.add(point)
        targets.append(Target(i, target_id, kind, name, source, label, ordinal, arm, bin_ref))  # type: ignore[arg-type]
    return tuple(targets)
