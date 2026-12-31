"""Generated targets for code points and their checks against the measurement (U3a, spec section 7).

A generator beside the simulator's slang (decision D6) reads the DUT and
writes a table ``kirimasim-unr.targets/1``. For each line or branch point
of the DUT it gives a condition, sampled at the clock edge like a cover
property, under which the point executes. For a toggle point (U4a, one
direction of one bit of a register) the condition, sampled at an edge,
holds when that edge changes the bit in that direction: the register's
next value against its current one. Its point counts in the time slot of
that edge, as a line executed at that edge does. UNR does not evaluate
SystemVerilog, and it does not trust the table either. Before any target
is searched or proven, the table must pass these checks:

- Mapping: the table is for this DUT (top, clock, the source's SHA-256).
  Every target names a measured point of the coverage, by its position
  in the DUT, ``ordinal`` and ``arm``; an arm that differs is a shifted
  ordinal or a swapped direction. The arms of a branch statement are all
  of its measured arms, and the statement itself has a line target.
- Counts: monitors built from the conditions are added to a copy of the
  DUT, and the test runs again on the copy. Each monitor must succeed as
  often as its point counts, and the DUT's own points must count as
  before (the monitors change nothing).
- Structure: a line target may name its ``parent``, the branch arm whose
  block holds the statement. For each line target with arms or a parent a
  further monitor ``unr_x_<id>`` holds when the arms' conditions are not
  exactly one of them true while the statement executes, or one is true
  while it does not, or when the statement's condition differs from its
  parent arm's. It must never succeed in the test. The checkers search and
  prove it later like any cover.

What the checks cannot show (a condition wrong only in states no test
visits) is why the proof later checks the structure with a verifier as
well (spec section 7, U3c): a code point is proven unreachable only when
every structure monitor from its statement up to a root statement is
proven unreachable and the root's condition is ``1'b1`` (a statement at
the top of the clocked block runs at every edge). What remains trusted is
how the generator splits a statement's condition among its arms (the RTL
condition of an ``if`` or the items of a ``case``), and for a toggle the
next-value expression; candidates say so in their checked scope. Toggles of inputs, of the clock
and of nets that change between edges have no target: the edge sampling
cannot see them (spec section 7: unsupported).

A toggle target names its signal (``signal``: the declared name); its bit
is the arm's offset from the least significant bit of the packed value, as
the simulator counts it, and the monitors read it as ``(signal >> N) & 1``.
``register_problem`` accepts it only for a register of the clock: declared
at the point's position as an item of the top module itself, and written
only in ``always_ff`` or ``always`` blocks on ``@(posedge <clock>)``
(``rtl.Module`` reads the text conservatively). Its structure monitor
``unr_x_<id>`` compares, from the second edge on, the target one edge
earlier (a shadow register) with the bit's actual change between the two
edges: proven unreachable, the target holds exactly when the bit toggles
that way.

The monitors are written at the end of the top module. Child conditions
qualify signal names with the instance path. Check their scope in the
elaborated module and regenerate the table before using any such condition.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import procs, rtl, states, terms
from .coverage import read_measurement, successful_rerun
from .errors import InputError
from .jsonutil import U32, U64, JsonError, load_json_strict, sha256_hex
from .plan import TABLE_KINDS, TOGGLE_ARM

SCHEMA = "kirimasim-unr.targets/1"
MULTI_SCHEMA = "kirimasim-unr.targets/2"
MULTI_VERSION = "0.5/multi-file/"
KINDS = TABLE_KINDS
DEFINITIONS = ("code-1", "code-2", "code-3", "code-4")
TARGET_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
LABEL_PREFIX = "unr_t_"
DECISION_PREFIX = "unr_x_"
# A branch arm as the simulator names it: an if's true or false, a case item's zero-based index, or default.
BRANCH_ARM = re.compile(r"true|false|default|0|[1-9][0-9]{0,5}")
# Four-valued constructs in a DUT: X/Z literals, wildcards, case equality, casex/casez, $isunknown.
# White space may separate a literal's base from its digits (4'b 1x).
FOUR_STATE = re.compile(r"'[sS]?[bBoOhHdD]\s*[0-9a-fA-F_]*[xXzZ?]|'[xXzZ]|===|!==|==\?|!=\?|\bcase[xz]\b"
                        r"|\$isunknown\b")
# The shadow registers of the toggle monitors: the previous bit, the previous target, and "past the first edge".
SHADOW_PREFIXES = ("unr_p_", "unr_s_", "unr_v_")
AFTER_FIRST = "unr_v_after_first"  # Reserved by SHADOW_PREFIXES, only in an optional second search.
SIGNAL = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
# A condition goes into a cover property as it is. These would end or comment out the statement.
FORBIDDEN = (";", "//", "/*", "*/", "`", "\n", "\r")
MONITOR_TIMEOUT_S = 600
CHILD_VERSION = "0.5/with-children/"

# Reasons for a point whose target cannot be used (MAPPING_ERROR, spec section 7).
TARGET_NOT_FOUND = "TARGET_NOT_FOUND"
ARM_MISMATCH = "ARM_MISMATCH"
DECISION_INCOMPLETE = "DECISION_INCOMPLETE"
TARGET_COUNT_MISMATCH = "TARGET_COUNT_MISMATCH"
DECISION_VIOLATED = "DECISION_VIOLATED"
MONITOR_CHANGED_DESIGN = "MONITOR_CHANGED_DESIGN"


@dataclass(frozen=True)
class Target:
    id: str
    kind: str
    instance: str  # Relative to the DUT; "" is the DUT itself.
    line: int
    column: int
    ordinal: int
    arm: str
    condition: str
    parent: str = ""  # Line targets: the branch arm whose block holds the statement; "" at the top.
    signal: str = ""  # Toggle targets: the declared name; the bit is the arm's offset.
    expression: terms.Terms | None = None
    event: states.Event | None = None

    @property
    def starts_here(self) -> bool:
        return self.event is not None and self.event.starts_here

    @property
    def shadowed(self) -> bool:
        return self.kind in ("toggle", "fsm") and self.searchable

    @property
    def searchable(self) -> bool:
        return bool(self.condition)  # X-only rows have a counter but no binary goal.

    @property
    def name(self) -> str:
        """A toggle target's declared signal name."""
        return self.signal

    @property
    def bit(self) -> str:
        """A toggle target's bit, by its offset from the least significant bit of the packed value."""
        return f"((({self.signal}) >> {self.arm.partition('@')[2]}) & 1'b1)"

    @property
    def label(self) -> str:
        return LABEL_PREFIX + self.id

    @property
    def position(self) -> tuple[str, int, int]:
        return self.instance, self.line, self.column

    @property
    def key(self) -> tuple[str, str, int, int, int]:
        return self.kind, self.instance, self.line, self.column, self.ordinal


@dataclass(frozen=True)
class SourceSet:
    """Identity supplied by the plan and input bytes. Table paths are never opened."""

    ordered: tuple[tuple[str, str], ...]
    compilation: str
    top_index: int

    def record(self) -> dict[str, Any]:
        return {"sources": [{"path": path, "sha256": sha} for path, sha in self.ordered],
                "compilation": self.compilation}


@dataclass(frozen=True)
class Table:
    display: str
    sha256: str
    generator: dict[str, str]
    definitions: str
    top: str
    clock: str
    source_sha256: str
    targets: tuple[Target, ...]
    data: bytes = field(default=b"", repr=False)  # The file as read, for the evidence.
    default_parameters: dict[str, str] = field(default_factory=dict)
    source_set: SourceSet | None = None

    def record(self) -> dict[str, Any]:
        return {**(self.source_set.record() if self.source_set else {}),
                "sha256": self.sha256, "generator": dict(self.generator), "definitions": self.definitions,
                "targets": len(self.targets)}

    def by_id(self) -> dict[str, Target]:
        return {t.id: t for t in self.targets}

    @property
    def with_children(self) -> bool:
        return _with_children(self.generator)

    def arms(self, statement: Target) -> list[Target]:
        return [t for t in self.targets if t.kind == "branch" and t.position == statement.position]

    def statement(self, target: Target) -> Target | None:
        """The line target of the statement a target belongs to: itself for a line, the line at an arm's place."""
        if target.kind == "line":
            return target
        return next((t for t in self.targets if t.kind == "line" and t.position == target.position), None)

    def toggles(self) -> list[Target]:
        return [t for t in self.targets if t.kind == "toggle"]

    def shadowed(self) -> list[Target]:
        return [t for t in self.targets if t.shadowed]

    def monitor_labels(self, toggles: bool = True) -> dict[str, set[str]]:
        """Each structure monitor's label and the targets it makes unusable when it holds."""
        found = {DECISION_PREFIX + s.id: self.affected(s) for s, _, _ in self.checks()}
        groups: dict[tuple, set[str]] = {}
        for t in self.targets:
            if t.expression:
                groups.setdefault(t.position, set()).add(t.id)
        found.update({DECISION_PREFIX + t.id: groups[t.position] for t in self.targets
                      if t.expression and t.searchable})
        if toggles:
            found.update({DECISION_PREFIX + t.id: {t.id} for t in self.shadowed()})
        return found

    def checks(self) -> list[tuple[Target, list[Target], Target | None]]:
        """Each line target with a structure to check: its arms (a branch statement) and its parent arm."""
        by_id = self.by_id()
        found = []
        for target in self.targets:
            if target.kind != "line":
                continue
            arms = self.arms(target)
            parent = by_id[target.parent] if target.parent else None
            if arms or parent is not None:
                found.append((target, arms, parent))
        return found

    def chain(self, target: Target) -> list[Target]:
        """The statements that anchor a target, from its own up to a root (a statement without a parent).

        Empty when an arm has no statement line target. ``load`` refuses cycles.
        """
        by_id = self.by_id()
        found: list[Target] = []
        statement = self.statement(target)
        while statement is not None:
            found.append(statement)
            parent = by_id[statement.parent] if statement.parent else None
            statement = self.statement(parent) if parent is not None else None
        return found

    def affected(self, statement: Target) -> set[str]:
        """The targets a failed structure monitor of ``statement`` makes unusable.

        A mismatch with the parent arm may be the parent's fault: the
        parent's whole statement goes, with everything anchored under it.
        """
        base = statement
        if statement.parent:
            base = self.statement(self.by_id()[statement.parent]) or statement
        return {t.id for t in self.targets if base in self.chain(t)} | {base.id}


def decision_condition(statement: Target, arms: list[Target]) -> str:
    """True when the arms do not pick exactly the executions of the statement (spec section 7)."""
    any_arm = " || ".join(f"({a.condition})" for a in arms)
    pairs = [f"(({a.condition}) && ({b.condition}))" for i, a in enumerate(arms) for b in arms[i + 1:]]
    violation = f"((({statement.condition}) != 1'b0) != (({any_arm}) != 1'b0))"
    return " || ".join([violation, *pairs])


def structure_condition(statement: Target, arms: list[Target], parent: Target | None) -> str:
    """True when the arms do not partition the statement's executions, or the statement leaves its parent arm."""
    parts = [decision_condition(statement, arms)] if arms else []
    if parent is not None:
        parts.append(f"((({statement.condition}) != 1'b0) != (({parent.condition}) != 1'b0))")
    return " || ".join(parts)


@dataclass
class Check:
    """The checks' outcome: the problem of each target that failed, by target ID."""

    problems: dict[str, tuple[str, str]] = field(default_factory=dict)
    record: dict[str, Any] = field(default_factory=dict)

    def fail(self, target: Target, reason: str, message: str) -> None:
        self.problems.setdefault(target.id, (reason, message))

    def summarize(self) -> None:
        self.record["status"] = "FAILED" if self.problems else "CHECKED"
        self.record["failed"] = sorted(self.problems)


def _text(value: Any, src: str, where: str, empty: bool = False) -> str:
    if not isinstance(value, str) or not value.isprintable() or len(value) > 1000 or (not value and not empty):
        raise InputError(src, where, "1000文字までの印字可能な文字列が必要です")
    return value


def _int(value: Any, src: str, where: str, least: int) -> int:
    if type(value) is not int or value < least:
        raise InputError(src, where, f"{least} 以上の整数が必要です")
    return value


def _condition(value: Any, src: str, where: str) -> str:
    text = _text(value, src, where)
    if any(token in text for token in FORBIDDEN) or not text.isascii():
        raise InputError(src, where, "条件に ; や注釈、改行、マクロ、ASCII 以外の文字は書けません")
    depth = 0
    for char in text:
        depth += {"(": 1, ")": -1}.get(char, 0)
        if depth < 0:
            break
    if depth != 0:
        raise InputError(src, where, "括弧が対応していません")
    return text


def _with_children(generator: dict[str, str]) -> bool:
    return generator["name"] == "unr-targets" and generator["version"].startswith(CHILD_VERSION)


def load(path: Path, display: str, *, source_set: SourceSet | None = None) -> Table:
    """Read and check the form of a table (exit 2 when it is malformed)."""
    src = f"対応表 {display}"
    try:
        data = path.read_bytes()
    except OSError as error:
        raise InputError(src, None, f"読めません（{error.strerror}）") from None
    try:
        doc = load_json_strict(data)
    except JsonError as error:
        raise InputError(src, None, f"JSON として読めません（{error}）") from None
    if source_set is None and isinstance(doc, dict) and doc.get("schema") == MULTI_SCHEMA:
        raise InputError(src, "schema", "複数ファイルの対応表 targets/2 は、単一の formal.source を使う計画では"
                         "解析できません。元のファイル順とコンパイル単位で unr-targets --check-table を使ってください")
    keys = {"schema", "generator", "definitions", "top", "clock", "targets"}
    keys.update(("sources", "compilation") if source_set else ("source_sha256",))
    if not isinstance(doc, dict) or set(doc) - {"default_parameters"} != keys:
        raise InputError(src, None, "必須の欄は " + "、".join(sorted(keys)) + " で、任意の欄は default_parameters です")
    defaults = doc.get("default_parameters", {})
    if "default_parameters" in doc and (not isinstance(defaults, dict) or not defaults or any(
            not SIGNAL.fullmatch(name) or not isinstance(bits, str) or not re.fullmatch("[01]{1,64}", bits)
            for name, bits in defaults.items())):
        raise InputError(src, "default_parameters", "パラメーター名ごとに幅1〜64の2進文字列を指定してください")
    schema = MULTI_SCHEMA if source_set else SCHEMA
    if doc["schema"] != schema:
        raise InputError(src, "schema", f"{schema} ではありません")
    generator = doc["generator"]
    if not isinstance(generator, dict) or set(generator) != {"name", "version"}:
        raise InputError(src, "generator", "name と version だけを持つオブジェクトが必要です")
    generator = {k: _text(generator[k], src, f"generator.{k}") for k in ("name", "version")}
    if doc["definitions"] not in DEFINITIONS:
        raise InputError(src, "definitions", "code-1、code-2、code-3、code-4 のどれかです")
    children = _with_children(generator)
    if children and doc["definitions"] != "code-1":
        raise InputError(src, "definitions", "--with-children は code-1 の行・分岐専用です")
    if source_set:
        for key, expected in source_set.record().items():
            if doc[key] != expected:
                raise InputError(src, key, "DUT のファイル名・順序・SHA-256 またはコンパイル単位が計画と違います")
        if (doc["definitions"] != "code-1" or generator["name"] != "unr-targets"
                or not generator["version"].startswith(MULTI_VERSION)):
            raise InputError(src, "generator", "複数ファイルは unr-targets --top-only の code-1 専用です")
        source_sha256 = source_set.ordered[source_set.top_index][1]
    else:
        source_sha256 = doc["source_sha256"]
    if not isinstance(source_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", source_sha256):
        raise InputError(src, "source_sha256", "DUT のソースの SHA-256（16進の小文字64桁）が必要です")
    rows = doc["targets"]
    if not isinstance(rows, list) or not rows:
        raise InputError(src, "targets", "空でない配列が必要です")
    targets: list[Target] = []
    ids: set[str] = set()
    keys_seen: set[tuple[str, str, int, int, int]] = set()
    expression_table = doc["definitions"] == "code-3"
    fsm_table = doc["definitions"] == "code-4"
    row_keys = {"id", "kind", "instance", "line", "column", "ordinal", "arm"}
    if source_set:
        row_keys.add("source_index")
    for i, row in enumerate(rows):
        where = f"targets[{i}]"
        if not isinstance(row, dict) or not row_keys <= set(row):
            raise InputError(src, where, "必須の欄は " + "、".join(sorted(row_keys)) + " です")
        if source_set and (type(row["source_index"]) is not int or row["source_index"] != source_set.top_index):
            raise InputError(src, f"{where}.source_index", "入力順で数えた親モジュールのファイル番号と違います")
        if expression_table:
            fields = row_keys | {"left", "right", "operator"}
            if row["kind"] != "expression" or not fields <= set(row) <= fields | {"condition"}:
                raise InputError(src, where, "definitions が code-3 の表には左右の項と演算子を持つ expression が必要です")
        elif fsm_table:
            fields = row_keys | {"signal", "initial"}
            if row["kind"] != "fsm" or not fields <= set(row) <= fields | {"condition"}:
                raise InputError(src, where, "definitions が code-4 の表には signal、initial のある fsm が必要です")
        elif "condition" not in row or set(row) - row_keys - {"condition", "parent", "signal"}:
            raise InputError(src, where, "condition が必須です。任意の欄は line の parent、toggle の signal だけです")
        if not fsm_table and ("signal" in row) != (row.get("kind") == "toggle"):
            raise InputError(src, f"{where}.signal", "toggle の目標には signal が必要で、他の目標には書けません")
        target_id = row["id"]
        if not isinstance(target_id, str) or not TARGET_ID.fullmatch(target_id):
            raise InputError(src, f"{where}.id", "識別子（英字か _ で始まる64文字まで）が必要です")
        if target_id in ids:
            raise InputError(src, f"{where}.id", f"{target_id} が二度あります")
        kind = row["kind"]
        if not expression_table and not fsm_table and kind not in KINDS:
            raise InputError(src, f"{where}.kind", "line、branch、toggle のどれかです")
        arm = _text(row["arm"], src, f"{where}.arm", empty=True)
        if (kind == "line") != (arm == ""):
            raise InputError(src, f"{where}.arm", "line の arm は空、branch と toggle の arm は空でない文字列です")
        if kind == "toggle" and not TOGGLE_ARM.match(arm):
            raise InputError(src, f"{where}.arm", "toggle の arm は rise@<ビット> か fall@<ビット> です")
        if kind == "toggle" and doc["definitions"] != "code-2":
            raise InputError(src, f"{where}.kind", "toggle の目標は code-2 の対応表にだけ書けます")
        if kind == "branch" and not BRANCH_ARM.fullmatch(arm):
            # A case's X/Z items stay out through the DUT's four-valued constructs (four_state_constructs).
            raise InputError(src, f"{where}.arm",
                             "branch の arm は if の true・false、case の項目の番号（0 から）、default のどれかです")
        instance = _text(row["instance"], src, f"{where}.instance", empty=True)
        if instance and not children:
            raise InputError(src, f"{where}.instance", "DUT 直下（空文字列）以外の点には --with-children が必要です")
        if instance and not all(SIGNAL.fullmatch(part) for part in instance.split(".")):
            raise InputError(src, f"{where}.instance", "DUT からの相対パスを単純な識別子の列で指定してください")
        parent = _text(row.get("parent", ""), src, f"{where}.parent", empty=True)
        if parent and kind != "line":
            raise InputError(src, f"{where}.parent", "parent は line の目標だけに書きます（分岐の向きは文の line の目標に従います）")
        signal = ""
        if kind in ("toggle", "fsm"):
            signal = _text(row["signal"], src, f"{where}.signal")
            if not SIGNAL.match(signal):
                if fsm_table:
                    raise InputError(src, f"{where}.signal", "レジスタの名前（添字なし）が必要です")
                # The bit is the arm's offset from the least significant bit, as the simulator counts it
                # (review of U4a: an index names another bit in [0:7], and a byte has no range to see).
                raise InputError(src, f"{where}.signal",
                                 "宣言の名前（添字なし）です。ビットは arm の番号（最下位ビットからの位置）で決まります")
        ordinal = _int(row["ordinal"], src, f"{where}.ordinal", 0)
        expression = None
        if expression_table:
            if ordinal >= len(terms.ARMS) or terms.ARMS[ordinal] != arm:
                raise InputError(src, f"{where}.arm", "2項の論理式の ordinal と arm が一致しません")
            if row["operator"] not in ("&&", "||"):
                raise InputError(src, f"{where}.operator", "&& か || です")
            expression = terms.Terms(row["operator"], _condition(row["left"], src, f"{where}.left"),
                                     _condition(row["right"], src, f"{where}.right"))
            if expression.four_state_only(ordinal) == ("condition" in row):
                raise InputError(src, f"{where}.condition", "4値でだけ生じる結果に限り condition を省略します")
        event = None
        if fsm_table:
            event = states.event(_text(row["initial"], src, f"{where}.initial"), arm, src, where)
            if (event.destination is None) == ("condition" in row):
                raise InputError(src, f"{where}.condition", "unknown と other に限り condition を省略します")
        condition = _condition(row["condition"], src, f"{where}.condition") if "condition" in row else ""
        target = Target(target_id, kind, instance, _int(row["line"], src, f"{where}.line", 1),
                        _int(row["column"], src, f"{where}.column", 1),
                        ordinal, arm, condition, parent, signal, expression, event)
        if target.key in keys_seen:
            raise InputError(src, where, "同じ点の目標が二度あります")
        ids.add(target_id)
        keys_seen.add(target.key)
        targets.append(target)
    if expression_table or fsm_table:
        groups: dict[tuple, list[Target]] = {}
        for target in targets:
            groups.setdefault(target.position, []).append(target)
        for (_, line, column), group in groups.items():
            if fsm_table:
                events = [(t.ordinal, t.arm, t.event) for t in group if t.event]
                if len({t.signal for t in group}) != 1 or not states.complete(events):
                    raise InputError(src, "targets", f"行 {line} 列 {column} の同じレジスタの全状態・遷移が必要です")
            elif len(group) != len(terms.ARMS) or len({t.expression for t in group}) != 1:
                raise InputError(src, "targets", f"行 {line} 列 {column} の同じ論理式の全11点が必要です")
    by_id = {t.id: t for t in targets}
    for i, target in enumerate(targets):
        parent = by_id.get(target.parent) if target.parent else None
        if target.parent and (parent is None or parent.kind != "branch" or parent.instance != target.instance):
            raise InputError(src, f"targets[{i}].parent", f"{target.parent} は同じインスタンスの branch の目標ではありません")
    for i, target in enumerate(targets):
        if not target.parent:
            continue
        seen, current = {target.id}, by_id[target.parent]
        while current is not None:
            statement = next((t for t in targets if t.kind == "line" and t.position == current.position), None)
            if statement is None or not statement.parent:
                break
            if statement.id in seen:
                raise InputError(src, f"targets[{i}].parent", "parent がたどると元に戻ります（循環）")
            seen.add(statement.id)
            current = by_id[statement.parent]
    top, clock = doc["top"], doc["clock"]
    for name, value in (("top", top), ("clock", clock)):
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", value):
            raise InputError(src, name, "識別子が必要です")
    return Table(display, sha256_hex(data), generator, doc["definitions"], top, clock, source_sha256,
                 tuple(targets), data, defaults, source_set)


def check_table(table: Table, formal_top: str, clock: str, dut_sha256: str, dut_text: str) -> None:
    """The table must be for this DUT (exit 2 otherwise): its top, clock and source, and free labels."""
    src = f"対応表 {table.display}"
    if table.top != formal_top:
        raise InputError(src, "top", f"{table.top} で、計画の formal.top {formal_top} と違います")
    if table.clock != clock:
        raise InputError(src, "clock", f"{table.clock} で、計画の formal.clock {clock} と違います")
    if table.source_sha256 != dut_sha256:
        raise InputError(src, "source_sha256", "計画の formal.source と違う DUT の対応表です。生成し直してください")
    blanked = rtl.blank(dut_text)
    for i, target in enumerate(table.targets):
        if target.kind not in ("toggle", "fsm"):
            continue
        # The declaration at the point's position names the signal (its bit is the arm's offset).
        position = rtl.offset(dut_text, target.line, target.column)
        if not re.compile(rf"{re.escape(target.name)}\b").match(blanked, position):
            raise InputError(src, f"targets[{i}].signal",
                             f"DUT の {target.line} 行 {target.column} 列に {target.name} の宣言がありません")
    if any(prefix in dut_text for prefix in (LABEL_PREFIX, DECISION_PREFIX, *SHADOW_PREFIXES)):
        raise InputError(src, None, f"DUT に {'、'.join((LABEL_PREFIX, DECISION_PREFIX, *SHADOW_PREFIXES))} "
                                    "で始まる名前があり、監視の名前と衝突しえます")


def four_state_constructs(dut_text: str) -> list[str]:
    """The DUT's four-valued constructs, comments aside (at most five, as written).

    A generated condition is two-valued as the generator wrote it: an X item
    of a case, or an ``=== 1'bx``, may be hidden in it, and the proven model
    of the target then shows no free input for the X (spec PR-02).
    """
    found = []
    for match in FOUR_STATE.finditer(rtl.blank(dut_text)):
        if match.group(0) not in found:
            found.append(match.group(0))
    return found[:5]


def check_definitions(table: Table, measured: str) -> None:
    """The table's measurement definitions against the run's (spec section 7: a new definition is a new table).

    code-2 only adds toggle to code-1, so a code-1 table also fits a code-2 run.
    """
    if table.definitions != measured and not (table.definitions == "code-1" and measured == "code-2"):
        raise InputError(table.display, "definitions",
                         f"{table.definitions} の対応表ですが、シミュレーションの測定定義は {measured} です。"
                         "測定定義に合わせて生成し直してください")


def relative(instance: str, dut: str) -> str | None:
    if instance == dut:
        return ""
    if instance.startswith(dut + "."):
        return instance[len(dut) + 1:]
    return None


def check_mapping(table: Table, code: tuple[Any, ...], dut: str, dut_name: str = "") -> Check:
    """Each target against the measured points of the DUT instance ``dut`` (by position, ordinal and arm)."""
    check = Check()
    measured: dict[tuple[str, str, int, int, int], Any] = {}
    ambiguous = set()
    arms: dict[tuple[str, str, int, int], set[int]] = {}
    for point in code:
        inside = relative(point.instance, dut)
        if inside is None or point.count is None:
            continue
        key = (point.kind, inside, point.source[1], point.source[2], point.ordinal)
        if key in measured:
            ambiguous.add(key)
        measured[key] = point
        if point.kind in ("branch", "expression", "fsm"):
            arms.setdefault((point.kind, inside, point.source[1], point.source[2]), set()).add(point.ordinal)
    lines = {t.position for t in table.targets if t.kind == "line"}
    for target in table.targets:
        point = measured.get(target.key)
        if point is None:
            check.fail(target, TARGET_NOT_FOUND,
                       f"対応表の {target.id} が指す {target.kind} の点（行 {target.line}、列 {target.column}、"
                       f"番号 {target.ordinal}）が測定にありません")
        elif target.key in ambiguous:
            # targets/1 carries no file names. Never let a later row replace
            # another file's counts in a proof, even when scan can tell them apart.
            check.fail(target, "DUPLICATE_NAME", f"対応表の {target.id} が複数のファイルの点に一致します")
        elif (table.source_set or point.source_name) and (not dut_name or point.source_name != dut_name):
            check.fail(target, "SOURCE_MISMATCH", f"対応表の {target.id} の位置が formal.source と違います")
        elif point.arm != target.arm:
            check.fail(target, ARM_MISMATCH,
                       f"対応表の {target.id} は arm {target.arm!r} ですが、測定の点は {point.arm!r} です。"
                       "番号のずれか、分岐の向きの取り違えです")
    by_statement: dict[tuple[str, int, int], list[Target]] = {}
    for target in table.targets:
        if target.kind in ("branch", "expression", "fsm"):
            by_statement.setdefault(target.position, []).append(target)
    for position, members in by_statement.items():
        expected = arms.get((members[0].kind, *position), set())
        given = {t.ordinal for t in members}
        problem = None
        if given != expected:
            what = {"expression": "論理式", "fsm": "状態レジスタ", "branch": "分岐文"}[members[0].kind]
            need = "すべての向き（暗黙の else を含む）が要ります" if members[0].kind == "branch" else "全点が要ります"
            problem = (f"{what}（行 {position[1]}、列 {position[2]}）の測定の arm は番号 {sorted(expected)} で、"
                       f"対応表は {sorted(given)} です。{need}")
        elif members[0].kind == "branch" and position not in lines:
            problem = f"分岐文（行 {position[1]}、列 {position[2]}）自身の line の目標（文を実行する条件）がありません"
        if problem is not None:
            for target in members:
                check.fail(target, DECISION_INCOMPLETE, problem)
    # One wrong arm makes the whole statement unusable (spec section 7: all targets of the statement).
    for position, members in by_statement.items():
        failed = [check.problems[t.id] for t in members if t.id in check.problems]
        if failed:
            for target in members:
                check.fail(target, *failed[0])
    check.summarize()
    return check


def monitor_source(dut_text: str, table: Table, clock: str, simulation: bool = True, *,
                   after_first: frozenset[str] = frozenset()) -> tuple[str, int]:
    """The DUT with a cover property per target, and the line they are on.

    The covers go just before the ``endmodule`` of the table's top, on that
    line: no earlier or later line moves, so every point keeps its position.
    The simulation copy includes shadow registers for toggles and exact
    four-state term counters. The searched copy (simulation=False) has only
    binary goals and no shadow state (U4a/b).
    """
    text = rtl.blank(dut_text)  # A comment or a string may say "module" or "endmodule" too.
    found = re.search(rf"\bmodule\s+{re.escape(table.top)}\b", text)
    end = re.compile(r"\bendmodule\b").search(text, found.end()) if found else None
    if end is None:
        raise InputError(f"対応表 {table.display}", "top", f"DUT に module {table.top} ... endmodule が見つかりません")
    covers = []
    if after_first:
        # This gate belongs only to the retry. Never use it for counts, structure or proof.
        assert not simulation and after_first <= {t.label for t in table.toggles()}
        covers.append(f"logic {AFTER_FIRST} = 1'b0; always_ff @(posedge {clock}) {AFTER_FIRST} <= 1'b1;")
    for t in table.targets:
        if t.event and not t.searchable:
            # The restricted machine has no X or catch-all destinations.
            # check_counts requires zero observations of each such row.
            continue
        if t.expression:
            if not simulation and not t.searchable:
                continue
            condition = t.expression.count(t.ordinal, t.condition) if simulation else t.condition
            covers.append(f"{t.label}: cover property (@(posedge {clock}) ({condition}));")
            if t.searchable:
                violation = t.expression.violation(t.ordinal, t.condition, simulation=simulation)
                covers.append(f"{DECISION_PREFIX}{t.id}: cover property (@(posedge {clock}) ({violation}));")
            continue
        condition = f"{AFTER_FIRST} && ({t.condition})" if t.label in after_first else t.condition
        covers.append(f"{t.label}: cover property (@(posedge {clock}) ({condition}));")
    covers += [f"{DECISION_PREFIX}{s.id}: cover property (@(posedge {clock}) "
               f"({structure_condition(s, arms, parent)}));" for s, arms, parent in table.checks()]
    covers += [toggle_monitor(t, clock) for t in table.shadowed()] if simulation else []
    covers = " ".join(covers)
    line = dut_text.count("\n", 0, end.start()) + 1
    return dut_text[:end.start()] + covers + " " + dut_text[end.start():], line


def toggle_monitor(target: Target, clock: str) -> str:
    """Shadow registers for a toggle or a state change (U4a, U4c).

    From the second edge on, ``unr_s_`` holds the target and ``unr_p_`` the
    bit at the edge before. The monitor holds when the target then did not
    say exactly whether the bit changed in its direction between the two
    edges. Before the second edge ``unr_v_`` is 0 and the monitor holds
    nowhere. The registers only watch: the DUT's own logic stays as it was.
    """
    i = target.id
    if target.event:
        before, after = target.event.observation(target.signal)
        changed = f"unr_p_{i} && ({after})"
    else:
        before = target.bit
        changed = f"!unr_p_{i} && ({before})" if target.arm.startswith("rise") else f"unr_p_{i} && !({before})"
    return (f"logic unr_v_{i} = 1'b0, unr_p_{i} = 1'b0, unr_s_{i} = 1'b0; "
            f"always_ff @(posedge {clock}) begin unr_v_{i} <= 1'b1; unr_p_{i} <= ({before}); "
            f"unr_s_{i} <= (({target.condition}) != 1'b0); end "
            f"{DECISION_PREFIX}{i}: cover property (@(posedge {clock}) (unr_v_{i} && (unr_s_{i} != ({changed}))));")


# P12 places an if's or a case's branch points at its statement and those of a ?: at the '?'.
DECISION_STATEMENT = re.compile(r"(?:(?:unique0?|priority)\s+)?(?:if|case[xz]?)\b")


def conditional_at(dut_text: str, line: int, column: int) -> bool:
    """An omitted ?: has no table row. Use the measured byte position in the original source."""
    return rtl.blank(dut_text).startswith("?", rtl.offset(dut_text, line, column))


def branch_problem(target: Target, dut_text: str) -> str | None:
    """Why a branch target is not of an if or case statement (a ?: may count both arms on X: spec section 7)."""
    if DECISION_STATEMENT.match(rtl.blank(dut_text), rtl.offset(dut_text, target.line, target.column)):
        return None
    return (f"DUT の {target.line} 行 {target.column} 列は if 文でも case 文でもありません（?: の向きは、"
            "条件が X・Z のとき両方を数えうるので、網羅と排他を確かめられません）")


def register_problem(target: Target, dut_text: str, top: str, clock: str) -> str | None:
    """Why a toggle target's signal may change between clock edges, or None for a register of the clock.

    Conservative, on the text of the module ``top`` (``rtl.Module``): the
    declaration at the point's position names the signal and is an item of
    the module itself (the monitors read the module's names: a name declared
    in a generate block, a procedural block or a function is another
    signal); the signal is not a port; nothing forces it, connects it by
    ``.*``, uses it in a function, task or generate construct or names it
    from another module of the text by the top's name; and every
    use that may write it (an assignment's target in any form, an argument
    of a call, a port connection, a step) is the target of a nonblocking
    assignment in an ``always_ff`` or ``always`` block on exactly
    ``@(posedge <clock>)`` without delays or other event controls, with at
    least one such use. It then changes in the edge's time slot alone.
    """
    name = target.name
    try:
        module = rtl.Module(dut_text, top)
    except rtl.ReadError as error:
        return f"DUT の文字列を読めません（{error}）"
    declaration = module.locate(target.line, target.column)
    if declaration is None or module.word(declaration) != name:
        return f"{target.line} 行 {target.column} 列（トグルの点の宣言の位置）に {name} の宣言がありません"
    if any(module.word(i) == name for i in range(*module.header)):
        return f"{name} はポートです。立ち上がりの間にも変わりえます"
    item = module.item(declaration)
    if item is None or item.kind != "item":
        where = item.kind if item is not None else "モジュールの外"
        return (f"{name} の宣言が module {top} の直下にありません（{where} の中）。監視は module の直下の名前を"
                "読むので、別の信号を見ます")
    words = [module.word(i) for i in range(module.first, module.last)]
    if {"force", "release", "deassign"} & set(words):
        return "DUT に force・release・deassign があります"
    if any(a == "." and b == "*" for a, b in zip(words, words[1:])):
        return "DUT に .* のポート接続があります。同じ名前の信号がつながりえます"
    outside = module.outside_uses(name)
    if outside:
        return f"別のモジュールが {name} を階層名で使います（{module.where(outside[0])}）。書き換えるおそれがあります"
    writes = 0
    for i, how in module.uses(name, skip=declaration):
        use = module.item(i)
        kind = use.kind if use is not None else "モジュールの外"
        if kind not in rtl.PROCEDURAL + ("item", "assign", "property", "sequence"):
            return f"{name} を {kind} の中で使います。読むだけかを確かめられません"
        if not how:
            continue
        assert use is not None
        if how != "<=" and kind in rtl.PROCEDURAL:
            what = {"=": "ブロッキング代入", "step": "++ か --", "call": "呼び出しの引数か for"}.get(how, how)
            return (f"{name} を {what} で書き換えるおそれがあります（{module.where(i)}。"
                    "nonblocking 代入（<=）だけを扱います）")
        if kind not in ("always_ff", "always") or use.header != f"@ ( posedge {clock} )":
            where = f"{kind} {use.header}".strip() if kind in rtl.PROCEDURAL else \
                {"item": "宣言かインスタンス", "assign": "assign"}.get(kind, kind)
            return (f"{name} を {where} で書き換えるおそれがあります（{module.where(i)}。"
                    f"always_ff @(posedge {clock}) だけで書き換える信号を扱います）")
        inside = {module.word(k) for k in range(use.body, use.last)}
        if inside & {"#", "@", "wait", "fork"}:
            return f"{name} を書き換える always_ff の中に遅延かイベント制御があります（{module.where(i)}）"
        writes += 1
    if writes == 0:
        return f"{name} を always_ff @(posedge {clock}) で書き換える文がありません（下位のインスタンスが駆動する信号かもしれません）"
    return None


def scope_problem(target: Target, dut_text: str, top: str, clock: str = "") -> str | None:
    """Why a line or branch target's names may not be the statement's (the monitors read the module's names).

    The statement must be in a procedural block of the module ``top`` itself
    (not in a generate construct, a function or a task), and the block must
    declare no names of its own, which a condition could shadow.
    """
    try:
        module = rtl.Module(dut_text, top)
    except rtl.ReadError as error:
        return f"DUT の文字列を読めません（{error}）"
    return _statement_scope(target, module, top, clock)


def _statement_scope(target: Target, module: rtl.Module, top: str, clock: str) -> str | None:
    token = module.locate(target.line, target.column)
    item = module.item(token) if token is not None else None
    if item is None:
        return f"DUT の {target.line} 行 {target.column} 列に文がありません"
    if item.kind not in rtl.PROCEDURAL:
        return (f"{target.line} 行の文は module {top} の直下の always や initial の中にありません（{item.kind} の中）。"
                "監視は module の直下の名前を読むので、文の名前と違いえます")
    if (target.instance or target.expression) and (item.kind != "always_ff" or item.header != f"@ ( posedge {clock} )"):
        what = "子の文" if target.instance else "論理式"
        return f"{target.line} 行の{what}は always_ff @(posedge {clock}) の中にありません"
    if module.declares(item):
        return (f"{target.line} 行の文を囲む {item.kind} のブロックが名前を宣言しています。"
                "監視の条件は module の直下の名前を読むので、文の名前と違いえます")
    return None


def _child_scopes(table: Table, dut_text: str, modules: dict[str, str]) -> None:
    """Resolve the path against inspect, then check the actual definition, including its event."""
    parsed: dict[str, rtl.Module] = {}
    for target in table.targets:
        if not target.instance:
            continue
        name = modules.get(target.instance)
        if not name:
            raise InputError(table.display, target.id,
                             f"kirimasim inspect で子インスタンス {target.instance} を確認できません")
        if name not in parsed:
            try:
                parsed[name] = rtl.Module(dut_text, name)
            except rtl.ReadError as error:
                raise InputError(table.display, target.id, f"module {name} を読めません（{error}）") from None
        problem = _statement_scope(target, parsed[name], name, table.clock)
        if problem:
            raise InputError(table.display, target.id, f"{target.instance} の {problem}")


@dataclass
class MonitorRun:
    directory: Path
    record: dict[str, Any]
    coverage: dict[str, Any] | None


def run_monitors(simulator: Path, args: tuple[str, ...], cwd: Path | None, dut_arg: str, monitored: str,
                 work: Path, *, identify: bool = False) -> MonitorRun:
    """Run the test again with the DUT source replaced by the monitored copy (written to ``work``)."""
    work.mkdir(parents=True)
    (work / "dut.sv").write_text(monitored, encoding="utf-8")
    # The monitored file lives outside the original coverage root. Give it
    # its own root so that its points have a verifiable nonempty file name.
    new_args = [f"--coverage-root={work}"] if identify else []
    for arg in args:
        if identify and arg.startswith("--coverage-root="):
            continue
        if arg == dut_arg:
            arg = str(work / "dut.sv")
        elif arg.startswith("--coverage="):
            arg = f"--coverage={work / 'coverage.json'}"
        elif arg.startswith("--result="):
            arg = f"--result={work / 'result.json'}"
        new_args.append(arg)
    display = ["kirimasim", *("--coverage-root=<monitors>" if identify and a.startswith("--coverage-root=")
                              else "<monitors>/dut.sv" if a == str(work / "dut.sv")
                              else "--coverage=<monitors>/coverage.json" if a.startswith("--coverage=")
                              else "--result=<monitors>/result.json" if a.startswith("--result=")
                              else a for a in new_args)]
    execution = procs.run([str(simulator), *new_args], cwd or work, MONITOR_TIMEOUT_S,
                          work / "stdout.txt", work / "stderr.txt", display)
    record: dict[str, Any] = {"execution": execution.record()}
    coverage = None
    try:
        result = load_json_strict((work / "result.json").read_bytes())
        coverage = read_measurement(work / "coverage.json", result, str(work / "coverage.json"))
    except (OSError, JsonError) as error:
        record["problem"] = f"監視を加えた実行の結果ファイルかカバレッジを読めません（{error}）"
        return MonitorRun(work, record, None)
    if (not successful_rerun(result, execution.returncode)
            or (identify and result.get("args") != new_args)):
        record["problem"] = "監視を加えた実行が正常に完走しませんでした"
    if not isinstance(coverage, dict) or not isinstance(coverage.get("code"), dict):
        record["problem"] = "監視を加えた実行のカバレッジにコードの点がありません"
        coverage = None
    return MonitorRun(work, record, coverage)


def _monitor_counts(coverage: dict[str, Any], labels: set[str],
                    parent: str = "") -> tuple[dict[tuple, int], dict[str, int]]:
    """Never pick the last of two rows whose file numbers cannot be compared across runs."""
    code, directives = coverage.get("code"), coverage.get("directives")
    points = code.get("points") if isinstance(code, dict) else None
    if not isinstance(points, list) or not isinstance(directives, list):
        raise ValueError("code.points または directives が配列ではありません")
    def check_parent(row: dict[str, Any]) -> None:
        names, source = coverage.get("sources"), row.get("source")
        if (not isinstance(names, list) or names.count("dut.sv") != 1
                or not isinstance(source, list) or len(source) != 3 or type(source[0]) is not int
                or source[0] != names.index("dut.sv")):
            raise ValueError("監視付きの測定で親のファイル名を確認できません")

    measured = {}
    for i, row in enumerate(points):
        source = row.get("source") if isinstance(row, dict) else None
        if (not isinstance(source, list) or len(source) != 3
                or any(type(x) is not int or not 0 <= x <= U32 for x in [*source, row.get("ordinal")])
                or any(not isinstance(row.get(k), str) for k in ("kind", "instance", "arm"))
                or type(row.get("count")) is not int or not 0 <= row["count"] <= U64):
            raise ValueError(f"code.points[{i}] の識別子または回数が不正です")
        if parent and row["instance"] == parent:
            check_parent(row)
        key = (row["kind"], row["instance"], source[1], source[2], row["ordinal"], row["arm"])
        if key in measured:
            raise ValueError(f"code.points[{i}] と同じ位置・番号・向きの点が複数あります")
        measured[key] = row["count"]
    successes = {}
    for row in directives:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str) or row["name"] not in labels:
            continue
        name, count = row["name"], row.get("successes")
        if parent:
            check_parent(row)
        if name in successes:
            raise ValueError(f"監視 {name} の行が複数あります")
        if row.get("kind") != "cover-property" or type(count) is not int or not 0 <= count <= U64:
            raise ValueError(f"監視 {name} の種類または回数が不正です")
        successes[name] = count
    return measured, successes


def check_counts(table: Table, check: Check, code: tuple[Any, ...], dut: str, run: MonitorRun,
                 monitor_line: int) -> None:
    """Each monitor's successes against its point's count, and the DUT's points against the original run."""
    counts: dict[str, Any] = {"status": "CONSISTENT", "mismatches": [], "changed": []}
    original = {(p.kind, p.instance, p.source[1], p.source[2], p.ordinal, p.arm): p.count
                for p in code if p.count is not None}
    try:
        if run.coverage is None or "problem" in run.record:
            raise ValueError(run.record.get("problem", "監視のカバレッジがありません"))
        if len(original) != sum(p.count is not None for p in code):
            raise ValueError("元の測定に同じ位置・番号・向きの点が複数あります")
        labels = {f"{dut}.{t.label}" for t in table.targets} | {f"{dut}.{n}" for n in table.monitor_labels()}
        monitored, successes = _monitor_counts(run.coverage, labels, dut if table.source_set else "")
    except ValueError as error:
        counts["status"] = "NOT_RUN"
        counts["message"] = str(error)
        for target in table.targets:
            check.fail(target, TARGET_COUNT_MISMATCH, "監視の回数を確かめられません: " + counts["message"])
        check.record["counts"] = counts
        check.summarize()
        return
    for key, count in sorted(original.items(), key=repr):
        if monitored.get(key) != count:
            counts["changed"].append({"point": list(key), "count": count, "monitored": monitored.get(key)})
    extra = [k for k in monitored if k not in original
             and not (k[1] == dut and k[2] == monitor_line)]
    for key in sorted(extra, key=repr):
        counts["changed"].append({"point": list(key), "count": None, "monitored": monitored[key]})
    for target in table.targets:
        key = (target.kind, dut + (f".{target.instance}" if target.instance else ""), target.line, target.column,
               target.ordinal, target.arm)
        count = original.get(key)
        got = successes.get(f"{dut}.{target.label}")
        if target.starts_here and got is not None:
            got += 1  # The declaration initializer is observed before the first edge.
        if target.event and not target.searchable:
            got = 0
        if count is None or got != count:
            counts["mismatches"].append({"target": target.id, "count": count, "monitor": got})
    by_id = table.by_id()
    for label, affected in table.monitor_labels().items():
        got = successes.get(f"{dut}.{label}")
        if got != 0:
            target_id = label[len(DECISION_PREFIX):]
            counts["decisions"] = counts.get("decisions", []) + [{"statement": target_id, "monitor": got}]
            what = ("状態への進入・遷移の目標が実際の状態変化と合いません" if by_id[target_id].event else
                    "式の目標が項の真理値表と合いません" if by_id[target_id].expression else
                    "トグルの目標の条件が、そのビットの実際の変化と合いません" if by_id[target_id].kind == "toggle"
                    else "分岐文の向きが文の実行を網羅・排他していないか、文の条件が親の向きの条件と違います")
            for affected_id in sorted(affected):
                check.fail(by_id[affected_id], DECISION_VIOLATED,
                           f"目標 {target_id} の構造の監視 {label} が試験で成り立ちました（{what}）")
    if counts["changed"]:
        counts["status"] = "CHANGED"
        for target in table.targets:
            check.fail(target, MONITOR_CHANGED_DESIGN,
                       "監視を加えた DUT で、元の点の回数が変わりました。監視が DUT の動作を変えています")
    elif counts["mismatches"] or counts.get("decisions"):
        counts["status"] = "MISMATCH"
        failed_kinds = {t.kind for t in table.targets if t.id in {m["target"] for m in counts["mismatches"]}}
        for target in table.targets:
            if target.kind in failed_kinds:
                # Spec section 7: one wrong count fails the generator for that kind.
                check.fail(target, TARGET_COUNT_MISMATCH,
                           f"{target.kind} の目標のどれかで、監視の成立回数と本体の count が違います"
                           "（生成器を不合格とし、その種類の目標を使いません）")
    check.record["counts"] = counts
    check.summarize()


def dut_argument(plan: Any, run: Any) -> str:
    """The recorded source argument of the DUT (``formal.source`` among ``simulation.sources``)."""
    target = plan.formal_source.path.resolve()
    for planned, recorded in zip(plan.sources, run.sources):
        if planned.path.resolve() == target:
            return recorded
    raise InputError(plan.display, "formal.source", "simulation.sources に formal.source がありません")


def family(kind: str) -> str:
    """Line and branch targets share the parent monitors and their evidence."""
    return "statement" if kind in ("line", "branch") else kind


def regenerate(table: Table, kind: str, source: bytes, work: Path) -> dict[str, Any]:
    """Bind the terms to the original AST even when a wrong table agrees on every test trace.

    Use only the user's executable, never a path or a command from the table.
    Failure withholds expression and FSM proofs. For child tables it also
    stops search before any hierarchical name is put in a monitor.
    """
    tool = Path(os.environ.get("UNR_TARGETS", "")).absolute()
    if not tool.is_file() or not os.access(tool, os.X_OK):
        return {"status": "NOT_RUN", "problem": "再生成用の UNR_TARGETS が未指定か実行できません"}
    work.mkdir()
    (work / "dut.sv").write_bytes(source)
    # Only fixed options can be selected. Never forward text from the version.
    version = table.generator["version"]
    if table.with_children:
        args = ["--with-children"]
        modes = version.removeprefix(CHILD_VERSION)
        for option in ("with-properties", "skip-conditional"):
            if modes.startswith(option + "/"):
                args.append("--" + option)
                modes = modes.removeprefix(option + "/")
    else:
        args = ["--" + kind]
        if table.generator["name"] == "unr-targets" and version.startswith("0.4/with-properties/"):
            args.insert(0, "--with-properties")
    args.extend((table.top, table.clock, "dut.sv"))
    output = work / "table.json"
    record: dict[str, Any] = {"status": "FAILED", "sha256": sha256_hex(tool.read_bytes())}
    run = procs.run([str(tool), *args], work, MONITOR_TIMEOUT_S, output, work / "stderr.txt", ["unr-targets", *args])
    record["execution"] = run.record()
    if run.timed_out or run.returncode != 0:
        record["problem"] = "元の DUT から対応表を再生成できません"
        return record
    try:
        fresh = load(output, "再生成した対応表")
    except InputError as error:
        record["problem"] = str(error)
        return record
    record["table_sha256"] = fresh.sha256
    if (fresh.generator, fresh.definitions, fresh.source_sha256, fresh.top, fresh.clock, fresh.default_parameters,
        fresh.by_id()) != (table.generator, table.definitions, table.source_sha256, table.top, table.clock,
                           table.default_parameters, table.by_id()):
        record["problem"] = "元の DUT から再生成した対応表と、計画の対応表が一致しません"
    else:
        record["status"] = "CHECKED"
    return record


def _check_source_set(table: Table, plan: Any, work: Path) -> dict[str, Any]:
    """Require the producer to reproduce the exact bytes with the plan's ordered paths."""
    tool = Path(os.environ.get("UNR_TARGETS", "")).absolute()
    if not tool.is_file() or not os.access(tool, os.X_OK):
        raise InputError(table.display, "generator", "複数ファイルの照合には UNR_TARGETS が必要です")
    work.mkdir()
    saved = work / "table.json"
    saved.write_bytes(table.data)
    flags = ["--top-only"]
    if plan.compilation == "single-unit":
        flags.append("--single-unit")
    modes = table.generator["version"].removeprefix(MULTI_VERSION)
    for option in ("with-properties", "skip-conditional"):
        if modes.startswith(option + "/"):
            flags.append("--" + option)
            modes = modes.removeprefix(option + "/")
    args = [*flags, plan.formal_top, plan.clock, *(s.text for s in plan.formal_sources)]
    run = procs.run([str(tool), f"--check-table={saved}", *args], plan.path.parent, MONITOR_TIMEOUT_S,
                    work / "stdout.txt", work / "stderr.txt", ["unr-targets", "--check-table=<table>", *args])
    if run.timed_out or run.returncode != 0:
        raise InputError(table.display, "targets", "元の全ファイルからの再生成と対応表が一致しません")
    return {"status": "CHECKED", "sha256": sha256_hex(tool.read_bytes()), "execution": run.record(),
            "table_sha256": table.sha256}


def _distinct_counts(table: Table, dut: str, runs: list[tuple[Any, ...]], failed: set[str]) -> dict[str, int]:
    """Count different observations of usable targets. File names and unrelated points cannot add evidence."""
    groups: dict[str, list[tuple]] = {}
    for t in table.targets:
        if t.id not in failed:
            groups.setdefault(family(t.kind), []).append((*t.key, t.arm))
    profiles: dict[str, set[tuple]] = {name: set() for name in groups}
    for code in runs:
        counts = {(p.kind, relative(p.instance, dut), *p.source[1:], p.ordinal, p.arm): p.count
                  for p in code if p.count is not None}
        for name, keys in groups.items():
            profiles[name].add(tuple(counts[key] for key in keys))
    return {name: len(values) for name, values in profiles.items()}


def check(table: Table, prep: Any, simulator: Path, work: Path,
          more: tuple[tuple[str, Any, tuple[Any, ...]], ...] = (), *,
          modules: dict[str, str] | None = None) -> Check:
    """All checks of the module docstring for the plan's run; the monitor run is left in ``work``.

    ``more`` are other runs of the same design (name, run, measured code
    points; the plan's ``code_target_runs``): each is run again with the
    monitors, in ``work-2``, ``work-3`` and so on, and a target fails if it
    fails on any run (spec section 7: the counts over several runs).
    """
    plan = prep.plan
    dut_text = prep.dut.data.decode("utf-8")
    check_table(table, plan.formal_top, plan.clock, prep.dut.sha256, dut_text)
    code = prep.coverage.code or ()
    result = check_mapping(table, code, plan.instance, prep.run.dut_name)
    if table.source_set:
        result.record["regeneration"] = _check_source_set(table, plan, work.parent / "regenerated")
    if table.with_children:
        # Two siblings can have identical coordinates and counts. Bind every
        # path and condition to the elaboration before inserting monitors.
        _child_scopes(table, dut_text, modules or {})
        reproduced = regenerate(table, "", prep.dut.data, work.parent / "regenerated")
        if reproduced["status"] != "CHECKED":
            raise InputError(table.display, "targets", reproduced["problem"])
        result.record["regeneration"] = reproduced
    monitored, line = monitor_source(dut_text, table, plan.clock)
    run = run_monitors(simulator, prep.run.args, prep.run.directory, dut_argument(plan, prep.run), monitored, work,
                       identify=bool(table.source_set))
    result.record["monitor"] = dict(run.record, line=line)
    check_counts(table, result, code, plan.instance, run, line)
    others = []
    for n, (name, simulation, measured) in enumerate(more, 2):
        sub = check_mapping(table, measured, plan.instance, simulation.dut_name)
        sub_run = run_monitors(simulator, simulation.args, simulation.directory, dut_argument(plan, simulation),
                               monitored, work.parent / f"{work.name}-{n}", identify=bool(table.source_set))
        check_counts(table, sub, measured, plan.instance, sub_run, line)
        for target_id, (reason, message) in sub.problems.items():
            result.problems.setdefault(target_id, (reason, f"{name} の実行で: {message}"))
        others.append({"run": name, "evidence": f"{work.name}-{n}/", "monitor": dict(sub_run.record, line=line),
                       **sub.record})
    result.record["runs"] = 1 + len(others)
    result.record["more_runs"] = others
    result.record["distinct_counts"] = _distinct_counts(
        table, plan.instance, [code, *(measured for _, _, measured in more)], set(result.problems))
    result.summarize()
    return result


def temporary_directory() -> Path:
    return Path(tempfile.mkdtemp(prefix="kirimasim-unr-targets-"))


def remove(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
