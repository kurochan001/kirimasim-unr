"""Cross-check bin conditions and automatic cross tuples against the elaborated bench.

Only the simple, static records in SIR_SPEC "Functional covergroup records
in format 1" are understood here. The constructor and sampling checks
are recorded separately, independently of the testbench waveform.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import binsample, modelgap, procs
from .errors import InputError, UnrError
from .jsonutil import sha256_hex
from .plan import BinSearch
from .scan import Prepared


@dataclass(frozen=True)
class Item:
    label: str
    source: tuple[int, int, int]
    bins: int
    points: tuple[int, ...]


def _design(raw: bytes, prep: Prepared) -> dict:
    # functional-1 hashes exactly these bytes (including the newline),
    # replacing only the source-name table, never filenames in the program.
    design = modelgap.parse(raw.decode())
    names = design["sources"]
    table = b"sources=" + json.dumps(names, ensure_ascii=False, separators=(",", ":")).encode()
    if tuple(names) != prep.coverage.sources or table not in raw:
        raise modelgap.Unreadable("ソース表を照合できません")
    numbers = json.dumps([str(i) for i in range(len(names))], separators=(",", ":")).encode()
    if sha256_hex(raw.replace(table, b"sources=" + numbers, 1)) != prep.coverage.design:
        raise modelgap.Unreadable("測定時の設計と一致しません")
    return design


def _items(design: dict, instance: tuple[int, ...], group: str) -> list[Item]:
    kind, body, block, instruction, _ = instance
    if kind not in (0, 1):
        raise modelgap.Unreadable
    proc = design["processes" if kind == 0 else "subroutines"][body]
    call = proc["blocks"][block]["instrs"][instruction]
    args = call["operands"]
    if (call["op"] != "syscall" or args[0].get("text") != "$coverage.new"
            or args[1] != {"": "name", "text": group}):
        raise modelgap.Unreadable
    pos = 2

    def number() -> int:
        nonlocal pos
        operand = args[pos]
        pos += 1
        if operand[""] != "const":
            raise modelgap.Unreadable
        c = design["constants"][operand["id"]]
        if c["type"]["kind"] != "U2" or c["type"]["width"] != 32 or any(c["bWords"]):
            raise modelgap.Unreadable
        value, = c["aWords"]
        return value

    def text() -> str:
        nonlocal pos
        operand = args[pos]
        pos += 1
        if operand[""] != "text" or not operand["text"]:
            raise modelgap.Unreadable
        return operand["text"]

    header = 0
    while pos < len(args) and args[pos][""] == "const":
        number()
        header += 1
    if header not in (0, 2, 4):
        raise modelgap.Unreadable
    items = []
    while pos < len(args):
        label = text()
        source = (number(), number(), number())
        bins, _, _, left, right = (number() for _ in range(5))
        if header == 4:
            number()  # type weight
        points = () if left == right == 0xffffffff else (left, right)
        while pos < len(args) and " " in args[pos].get("text", ""):
            tag = text()
            if tag == "bin names":
                for _ in range(number()):
                    text()
                    if number() != 0:  # Array runs have additional signed operands.
                        raise modelgap.Unreadable
            elif tag == "cross points" and points:
                n = number()
                if not 3 <= n <= 64:
                    raise modelgap.Unreadable
                points = tuple(number() for _ in range(n))
                if points[:2] != (left, right):
                    raise modelgap.Unreadable
            else:
                # User-defined, ignored and transition bins change tuple numbering.
                raise modelgap.Unreadable
        items.append(Item(label, source, bins, points))
    return items


def _compare(design: dict, prep: Prepared, spec: BinSearch) -> tuple[dict, dict]:
    rows = {p.target.id: p.bin_row for p in prep.points if p.bin_row}
    groups = {}
    checked = {}
    for key in spec.conditions:
        row = rows[key]
        instance = row.ref.instance
        if instance not in groups:
            groups[instance] = _items(design, instance, row.group)
        point = groups[instance][row.ref.point]
        if point.points or (point.label, point.source, point.bins) != (row.ref.label, row.source, row.bins):
            raise InputError(prep.plan.display, f"bin_search.conditions.{key}", "展開した coverpoint と一致しません")
    for key, members in spec.crosses.items():
        cross = rows[key]
        instance = cross.ref.instance
        items = groups[instance]
        item = items[cross.ref.point]
        field = f"bin_search.crosses.{key}"
        if item.points != tuple(rows[m].ref.point for m in members):
            raise InputError(prep.plan.display, field, f"展開した cross の項目順 {item.points} と一致しません")
        index, size = 0, 1
        for name in members:
            row = rows[name]
            point = items[row.ref.point]
            # The first point is most significant in a pure Cartesian cross.
            index = index * point.bins + row.ref.index
            size *= point.bins
        if (item.label, item.source, size, index) != (cross.ref.label, cross.source, cross.bins, cross.ref.index):
            raise InputError(prep.plan.display, field, "展開した自動 cross の位置、bin 数または番号と一致しません")
        checked[key] = {"points": list(item.points), "index": index}
    return checked, groups


def repeated_problem(catalog: dict) -> str | None:
    """The per-bin search and diagnostic sweep require the same evidence."""
    sampling = catalog.get("sampling", {})
    if sampling.get("repeated", {}).get("status") == "CHECKED":
        return None
    return sampling.get("message") or catalog.get("message") or "同じインスタンスへの複数回の採取を確認できません"


def check(simulator: Path, prep: Prepared, spec: BinSearch, directory: Path, *, per_bin_hits: bool = False) -> dict:
    args = ["--state=4", f"--top={prep.plan.top}", "--dump-sir=1"]
    if "--single-unit" in prep.run.args:
        args.append("--single-unit")
    # Instrumentation changes the design digest and the instruction index
    # of a constructor. Reproduce the measured design before resolving either.
    args.extend(a for a in prep.run.args if a.startswith(("--code-coverage=", "--coverage-scope=")))
    args.extend(prep.run.sources)
    path = directory / "catalog.sir"
    record = {"status": "UNAVAILABLE"}
    try:
        execution = procs.run([str(simulator), *args], prep.run.directory or directory, modelgap.TIMEOUT_S,
                              path, directory / "catalog-stderr.txt", ["kirimasim", *args])
        record["execution"] = execution.record()
        if execution.returncode != 0:
            return {**record, "message": "設計の展開に失敗しました"}
        design = _design(path.read_bytes(), prep)
    except modelgap.Unreadable as error:
        return {**record, "message": str(error)}
    except (OSError, UnrError, ValueError, TypeError, KeyError, IndexError, RecursionError):
        return {**record, "message": "展開した設計を読めません"}
    try:
        record["crosses"], groups = _compare(design, prep, spec)
    except (modelgap.Unreadable, KeyError, IndexError, TypeError, ValueError, AttributeError):
        return {**record, "message": "この covergroup の構築命令には対応していません"}
    record["sampling"] = binsample.check(design, prep, spec, groups, per_bin_hits=per_bin_hits)
    return {**record, "status": "CHECKED", "design": prep.coverage.design}
