"""Reading and checking a verification plan (spec IN-01)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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
TARGET_KINDS = DIRECTIVE_KINDS + BIN_KINDS
SUPPORTED_KIND = "cover-property"

BACKENDS = ("informal", "native")

IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
TARGET_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*")
# U1c drives multi-bit inputs (the fork alone). The bound only keeps testbenches finite.
MAX_INPUT_WIDTH = 65536
HIERARCHY_SEGMENT = re.compile(r"[^\s.]+")


@dataclass(frozen=True)
class Target:
    index: int
    id: str
    kind: str
    name: str
    source: tuple[int, int, int]
    label: str


@dataclass(frozen=True)
class FormalInput:
    name: str
    width: int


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
    require_object(data, display, None, ("schema", "simulation", "formal", "targets"))
    if data["schema"] != PLAN_SCHEMA:
        raise InputError(
            display, "schema", f"未知の版 {data['schema']!r} です（{PLAN_SCHEMA} だけを受理します）"
        )
    base = path.parent

    sim = require_object(
        data["simulation"], display, "simulation", ("result", "coverage", "top", "instance", "sources")
    )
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
    )
    formal_top = _identifier(formal["top"], display, "formal.top")
    formal_source = _plan_file(formal["source"], display, "formal.source", base)
    if not any(os.path.samefile(formal_source.path, s.path) for s in sources):
        raise InputError(display, "formal.source", "simulation.sources に含まれる DUT のファイルではありません")
    clock = _fixed(formal["clock"], display, "formal.clock", "clk")
    edge = _fixed(formal["edge"], display, "formal.edge", "posedge")
    initial = _fixed(formal["initial"], display, "formal.initial", "declared_or_free")
    inputs = _inputs(formal["inputs"], display, clock)
    assumptions = _assumptions(formal["assumptions"], display)
    depth = require_uint(formal["depth"], display, "formal.depth", limit=256, minimum=2)
    timeout_s = require_uint(formal["timeout_s"], display, "formal.timeout_s", limit=U64, minimum=1)
    backends = _backends(formal["backends"], display)

    targets = _targets(data["targets"], display, instance)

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
        clock=clock,
        edge=edge,
        initial=initial,
        inputs=inputs,
        assumptions=assumptions,
        depth=depth,
        timeout_s=timeout_s,
        backends=backends,
        targets=targets,
    )


def _plan_file(value: Any, display: str, field: str, base: Path) -> PlanFile:
    text = require_text(value, display, field)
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
        label = _identifier(item, display, f"formal.assumptions[{i}]")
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


def _targets(value: Any, display: str, instance: str) -> tuple[Target, ...]:
    items = require_list(value, display, "targets")
    if not items:
        raise InputError(display, "targets", "対象が空です")
    targets: list[Target] = []
    ids: set[str] = set()
    points: set[tuple[str, str]] = set()
    for i, item in enumerate(items):
        field = f"targets[{i}]"
        require_object(item, display, field, ("id", "kind", "name", "source", "label"))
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
        label = _identifier(item["label"], display, join(field, "label"))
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
        if (kind, name) in points:
            raise InputError(display, field, f"同じ測定点 {kind} {name} を二重に選択しています")
        points.add((kind, name))
        targets.append(Target(i, target_id, kind, name, source, label))  # type: ignore[arg-type]
    return tuple(targets)
