"""Checking a simulation run and classifying the selected points.

Spec IN-02 (the run is valid), IN-03 (classification) and IN-04 (mapping).
"""

from __future__ import annotations

import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import Any

from .errors import InputError
from .jsonutil import (
    JsonError,
    U32,
    U64,
    join,
    load_json,
    load_json_strict,
    require_list,
    require_object,
    require_text,
    require_uint,
    sha256_hex,
)
from .plan import (CODE_KINDS, DIRECTIVE_KINDS, EXPRESSION_ARM, SUPPORTED_KIND, TERM, TOGGLE_ARM,
                   BinRef, Plan, PlanFile, Target, fsm_arm, instance_id, source_names)

RESULT_SCHEMA = "kirimasim.result/1"
COVERAGE_SCHEMA = "kirimasim.coverage/1"
COVERAGE_DEFINITIONS = "functional-1"

# Simulator options that U0 accepts (spec IN-02.2). --single-unit also
# requires the DUT first, to keep the bench from changing its compilation.
VALUE_OPTIONS = ("state", "top", "coverage", "result", "seed", "code-coverage", "coverage-scope", "coverage-root")
# --coverage-scope may be given more than once (the union of the instances).
REPEATED_OPTIONS = ("coverage-scope",)
FLAG_OPTIONS = ("fail-on-error", "single-unit")
REQUIRED_OPTIONS = ("top", "coverage", "result")
# Checked against the plan instead of being recorded as run options.
PATH_OPTIONS = ("top", "coverage", "result")
DECIMAL = re.compile(r"(0|[1-9][0-9]*)")

# Classification (spec IN-03).
HIT = "HIT"
MISS = "MISS"
NO_ATTEMPT = "NO_ATTEMPT"
UNSUPPORTED = "UNSUPPORTED"
MAPPING_ERROR = "MAPPING_ERROR"
SCAN_CLASSES = (HIT, MISS, NO_ATTEMPT, UNSUPPORTED, MAPPING_ERROR)

# Reasons and warnings recorded for a point.
NOT_FOUND = "NOT_FOUND"
KIND_MISMATCH = "KIND_MISMATCH"
DUPLICATE_NAME = "DUPLICATE_NAME"
SOURCE_MISMATCH = "SOURCE_MISMATCH"
UNSUPPORTED_KIND = "UNSUPPORTED_KIND"
SOURCE_FILE_NUMBER_CHANGED = "SOURCE_FILE_NUMBER_CHANGED"
ARM_MISMATCH = "ARM_MISMATCH"
UNMEASURED = "UNMEASURED"
# Each new measurement kind selects a version irrespective of command-line order.
CODE_DEFINITIONS = {"line": 1, "branch": 1, "toggle": 2, "expression": 3, "fsm": 4}
EXPRESSION_REASONS = ("constant", "constant-folded", "timing-control", "no-instance")
FSM_REASONS = ("array", "mixed", "partial", "computed", "no-self", "one-value", "no-storage", "no-instance")
VACUOUS_SUCCESSES_ONLY = "VACUOUS_SUCCESSES_ONLY"
UNSELECTED_MAY_INCLUDE_TARGET = "UNSELECTED_MAY_INCLUDE_TARGET"

COUNTER_NAMES = {
    "cover-property": ("attempts", "successes", "vacuous"),
    "cover-sequence": ("attempts", "matches"),
}
POINT_KINDS = ("coverpoint-bin", "cross-bin", "coverpoint-default-bin")
UNMEASURED_KINDS = ("coverpoint-bin", "cross-bin")
HEX64 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class InputFile:
    role: str
    text: str
    path: Path
    sha256: str
    data: bytes


def read_input(role: str, label: str, item: PlanFile) -> InputFile:
    display = f"{label} {item.text}"
    try:
        data = item.path.read_bytes()
    except OSError as error:
        raise InputError(display, None, f"読めません（{error.strerror}）") from None
    return InputFile(role, item.text, item.path, sha256_hex(data), data)


# ---------------------------------------------------------------- result file


@dataclass(frozen=True)
class SimulationRun:
    tool: dict[str, Any]
    seed: int
    args: tuple[str, ...]
    options: tuple[str, ...]
    plusargs: tuple[str, ...]
    end_reason: str
    diagnostics_warnings: int
    report_warnings: int
    # Where the simulator ran, restored from --result; None when it was absolute.
    directory: Path | None = None
    code_kinds: tuple[str, ...] = ()  # --code-coverage, in the order given; empty without it.
    code_scopes: tuple[str, ...] = ()  # Every --coverage-scope; empty for the whole design.
    sources: tuple[str, ...] = ()  # The source arguments as recorded, in order.
    dut_name: str = ""  # The formal source relative to the K1 root, when recoverable.
    coverage_sha256_verified: bool = False


def verify_coverage_digest(result: Any, recorded: str, digest: str) -> bool:
    """kirimasim #280 binds each successful output to the bytes the writer used.

    UNR accepts a single coverage path. An absent array is a legacy run,
    never a successful digest comparison.
    """
    files = result.get("files") if isinstance(result, dict) else None
    if not isinstance(files, dict) or "coverage_sha256" not in files:
        return False
    if files.get("coverage") != [recorded]:
        raise JsonError("files.coverage が指定した出力先1件と一致しません")
    hashes = files["coverage_sha256"]
    if (not isinstance(hashes, list) or len(hashes) != 1 or not isinstance(hashes[0], str)
            or not re.fullmatch("[0-9a-f]{64}", hashes[0])):
        raise JsonError("files.coverage_sha256 は小文字の16進数64桁を1件含む配列にしてください")
    if hashes[0] != digest:
        raise JsonError("files.coverage_sha256 とカバレッジの SHA-256 が一致しません。"
                        "別の実行のファイルで上書きされていないか確認してください")
    return True


def successful_rerun(result: Any, returncode: int | None) -> bool:
    """Baseline and monitor runs must finish without assertion failures.

    Witness replay has its own policy for expected assertion violations.
    """
    if (returncode != 0 or not isinstance(result, dict) or result.get("schema") != RESULT_SCHEMA
            or result.get("stage") != "simulation" or type(result.get("exit_code")) is not int
            or result["exit_code"] != 0):
        return False
    end, reports = result.get("end"), result.get("reports")
    return (isinstance(end, dict) and end.get("reason") == "finish" and isinstance(reports, dict)
            and result.get("error_places", []) == []
            and all(type(reports.get(k)) is int and reports[k] == 0
                    for k in ("error", "fatal", "assertion_failures")))


def read_measurement(path: Path, result: Any, recorded: str) -> dict[str, Any]:
    """Check and decode the same bytes on a baseline, monitor run or replay."""
    data = path.read_bytes()
    verify_coverage_digest(result, recorded, sha256_hex(data))
    doc = load_json_strict(data)
    # A matching digest only identifies the bytes. A delta of one can
    # still come from impossible counts such as -1 followed by 0.
    try:
        _coverage_document(doc, f"カバレッジ {recorded}")
    except InputError as error:
        raise JsonError(str(error)) from None
    return doc


def check_result(plan: Plan, result: InputFile, coverage: InputFile) -> SimulationRun:
    """Check that the run completed normally and matches the plan (IN-02)."""
    src = f"結果ファイル {result.text}"
    doc = load_json(result.data, src)
    require_object(doc, src, None, ("schema", "tool", "args", "seed", "stage", "exit_code", "files"),
                   allow_unknown=True)
    if doc["schema"] != RESULT_SCHEMA:
        raise InputError(src, "schema", f"未知の版 {doc['schema']!r} です（{RESULT_SCHEMA} だけを受理します）")
    tool = require_object(doc["tool"], src, "tool", ("name", "version", "commit"), allow_unknown=True)
    for key in ("name", "version", "commit"):
        require_text(tool[key], src, join("tool", key))
    seed = require_uint(doc["seed"], src, "seed")
    if doc["stage"] != "simulation":
        raise InputError(src, "stage", f"シミュレーションまで進んでいません（{doc['stage']!r}）")
    exit_code = doc["exit_code"]
    if type(exit_code) is not int or exit_code != 0:
        raise InputError(src, "exit_code", f"シミュレーションが正常に終わっていません（{exit_code!r}）")
    require_object(doc, src, None, ("end", "reports"), allow_unknown=True)
    end = require_object(doc["end"], src, "end", ("reason",), allow_unknown=True)
    if end["reason"] != "finish":
        raise InputError(src, "end.reason", f"U0 は finish で完走した実行だけを受理します（{end['reason']!r}）")
    reports = require_object(
        doc["reports"], src, "reports", ("info", "warning", "error", "fatal", "assertion_failures"),
        allow_unknown=True,
    )
    for key in ("info", "warning", "error", "fatal"):
        require_uint(reports[key], src, join("reports", key))
    if reports["assertion_failures"] is None:
        raise InputError(src, "reports.assertion_failures",
                         "null です。アサーション失敗の有無を確かめられない実行は受理しません")
    require_uint(reports["assertion_failures"], src, "reports.assertion_failures")
    # Without --fail-on-error a failed assertion still ends with exit code 0
    # (plan review R6), so these counts are checked apart from the exit code.
    for key in ("error", "fatal", "assertion_failures"):
        if reports[key] != 0:
            raise InputError(src, join("reports", key),
                             f"{reports[key]} 件あります。エラーやアサーション失敗のある実行は根拠にしません")
    if doc.get("error_places", []) != []:
        raise InputError(src, "error_places", "正常終了した実行のエラー箇所は空の配列でなければなりません")
    diagnostics_warnings = 0
    if "diagnostics" in doc:
        diagnostics = require_object(doc["diagnostics"], src, "diagnostics", ("errors", "warnings"),
                                     allow_unknown=True)
        if require_uint(diagnostics["errors"], src, "diagnostics.errors") != 0:
            raise InputError(src, "diagnostics.errors", "エラボレーションのエラーがあります")
        diagnostics_warnings = require_uint(diagnostics["warnings"], src, "diagnostics.warnings")
    if "first_error" in doc:
        raise InputError(src, "first_error", "エラーが記録されています")

    args = require_list(doc["args"], src, "args")
    for i, arg in enumerate(args):
        if type(arg) is not str:
            raise InputError(src, f"args[{i}]", "文字列ではありません")
        if "\0" in arg:
            raise InputError(src, f"args[{i}]", "実行引数に NUL があります")
    options, recorded, sources, plusargs, scopes = _parse_args(args, src)
    expected_seed = int(options.get("seed", "0"))
    if seed != expected_seed:
        given = f"--seed={options['seed']}" if "seed" in options else "--seed がない"
        raise InputError(src, "seed", f"{seed} で、args の {given}（seed {expected_seed}）と合いません")
    if options["top"] != plan.top:
        raise InputError(src, "args", f"--top={options['top']} が計画のトップ {plan.top!r} と違います")

    files = require_object(doc["files"], src, "files", ("coverage",), allow_unknown=True)
    coverage_files = require_list(files["coverage"], src, "files.coverage")
    if coverage_files != [options["coverage"]]:
        raise InputError(src, "files.coverage",
                         f"--coverage={options['coverage']} の1件だけではありません（{coverage_files!r}）")
    try:
        verified = verify_coverage_digest(doc, options["coverage"], coverage.sha256)
    except JsonError as error:
        raise InputError(src, "files.coverage_sha256", str(error)) from None

    cwd = _simulation_directory(result.path, options["result"], src)
    _same_file(src, "--coverage", options["coverage"], cwd, plan.coverage.path, "simulation.coverage")
    if len(sources) != len(plan.sources):
        raise InputError(src, "args", f"ソースが {len(sources)} 個で、計画の {len(plan.sources)} 個と違います")
    for i, (arg, planned) in enumerate(zip(sources, plan.sources)):
        _same_file(src, "ソース", arg, cwd, planned.path, f"simulation.sources[{i}]")

    if plan.formal_sources:
        if ("single-unit" in options) != (plan.compilation == "single-unit"):
            raise InputError(src, "args", "コンパイル単位が formal.compilation と一致しません")
        for arg, source in zip(sources, plan.formal_sources):
            if (Path(arg) if cwd is None else cwd / arg).resolve() != source.path.resolve():
                raise InputError(src, "args", "ソースのパスが formal.sources と一致しません")
    elif "single-unit" in options and plan.sources[0].path.resolve() != plan.formal_source.path.resolve():
        raise InputError(src, "args", "--single-unit では DUT を先頭のソースにしてください")
    root = Path(options.get("coverage-root", "."))
    dut_name = ""
    if cwd is not None or root.is_absolute():
        try:
            root = (cwd / root if cwd is not None else root).resolve()
            dut_name = plan.formal_source.path.resolve().relative_to(root).as_posix()
        except ValueError:
            pass  # Outside the root: kirimasim writes the empty string.
        except (OSError, RuntimeError) as error:
            raise InputError(src, "args", f"--coverage-root を解決できません（{error}）") from None
    if plan.formal_sources and not dut_name:
        raise InputError(src, "args", "複数ファイルでは親のソースを --coverage-root の下に置いてください")
    return SimulationRun(
        tool=dict(tool),
        seed=seed,
        args=tuple(args),
        options=tuple(recorded),
        plusargs=tuple(plusargs),
        end_reason=end["reason"],
        diagnostics_warnings=diagnostics_warnings,
        report_warnings=reports["warning"],
        directory=cwd,
        code_kinds=tuple(options["code-coverage"].split(",")) if "code-coverage" in options else (),
        code_scopes=tuple(scopes),
        sources=tuple(sources),
        dut_name=dut_name,
        coverage_sha256_verified=verified,
    )


def _parse_args(args: list[str], src: str) -> tuple[dict[str, str], list[str], list[str], list[str], list[str]]:
    """Split the recorded command line into options, recorded options, sources, plusargs and coverage scopes."""
    options: dict[str, str] = {}
    recorded: list[str] = []
    sources: list[str] = []
    plusargs: list[str] = []
    scopes: list[str] = []
    for arg in args:
        if arg.startswith("+"):
            plusargs.append(arg)  # Stimulus of this run: recorded only (IN-02.2).
            continue
        if not arg.startswith("-"):
            sources.append(arg)
            continue
        name, equals, value = arg[2:].partition("=") if arg.startswith("--") else ("", "", "")
        accepted = name in VALUE_OPTIONS if equals else name in FLAG_OPTIONS
        if not accepted:
            raise InputError(src, "args",
                             f"受理するオプションではありません: {arg}（基準形と --seed、--fail-on-error、--single-unit、"
                             "--code-coverage、--coverage-scope、--coverage-root だけを受理します）")
        if name in options and name not in REPEATED_OPTIONS:
            raise InputError(src, "args", f"--{name} が2回あります")
        if equals and not value:
            raise InputError(src, "args", f"--{name} の値が空です")
        options[name] = value
        if name in REPEATED_OPTIONS:
            scopes.append(value)
        if name not in PATH_OPTIONS:
            recorded.append(arg)
    seed = options.get("seed")
    if seed is not None and (len(seed) > 20 or not DECIMAL.fullmatch(seed) or int(seed) > U64):
        raise InputError(src, "args", f"--seed={seed} は 2^64 未満の10進の整数ではありません")
    if options.get("state", "4") != "4":
        raise InputError(src, "args", f"--state={options['state']} の実行は U0 の対象外です（4値だけ）")
    for name in REQUIRED_OPTIONS:
        if name not in options:
            raise InputError(src, "args", f"--{name} がありません")
    if "code-coverage" in options:
        kinds = options["code-coverage"].split(",")
        if any(k not in CODE_KINDS for k in kinds) or len(set(kinds)) != len(kinds):
            raise InputError(src, "args", f"--code-coverage={options['code-coverage']} の種類が正しくありません"
                                          f"（{', '.join(CODE_KINDS)} を重複なくカンマで区切ります）")
    elif "coverage-scope" in options:
        raise InputError(src, "args", "--coverage-scope が --code-coverage なしで指定されています")
    if not sources:
        raise InputError(src, "args", "ソースの指定がありません")
    return options, recorded, sources, plusargs, scopes


def _simulation_directory(result_path: Path, result_arg: str, src: str) -> Path | None:
    """The directory the simulator ran in, from the --result argument.

    The result file records paths as given, without the working directory,
    so it is restored from where the plan found the file. Returns None when
    --result was absolute: then only absolute paths can be resolved.
    """
    if os.path.isabs(result_arg):
        return None
    parts = [part for part in PurePath(result_arg).parts if part != "."]
    if not parts or ".." in parts:
        raise InputError(src, "args",
                         f"--result={result_arg} から実行場所を一意に復元できません（.. を含むパス）")
    actual = result_path.parts
    if len(actual) <= len(parts) or list(actual[-len(parts):]) != parts:
        raise InputError(
            src, "args",
            f"--result={result_arg} が結果ファイルの場所と対応しません。"
            "ファイル名だけが同じ別のディレクトリの結果は受理しません",
        )
    return Path(*actual[: -len(parts)])


def _same_file(src: str, what: str, arg: str, cwd: Path | None, expected: Path, field_name: str) -> None:
    if os.path.isabs(arg):
        path = Path(arg)
    elif cwd is None:
        raise InputError(src, "args",
                         f"--result が絶対パスなので、相対パスの {what} {arg} の実行場所が一意に分かりません")
    else:
        path = Path(os.path.normpath(cwd / arg))
    if not path.is_file() or not os.path.samefile(path, expected):
        raise InputError(src, "args", f"{what} {arg} が計画の {field_name} と同じファイルではありません")


# -------------------------------------------------------------- coverage file


@dataclass(frozen=True)
class Directive:
    index: int
    kind: str
    name: str
    source: tuple[int, int, int]
    counts: dict[str, int]


@dataclass(frozen=True)
class CodePoint:
    """A row of the code part (kirimasim P12): a measured point, or an unmeasured one with a reason."""

    index: int
    kind: str
    instance: str
    source: tuple[int, int, int]
    ordinal: int
    arm: str
    count: int | None   # None for an unmeasured row.
    reason: str | None  # The unmeasured reason (loop, constant-folded, initializer, ...).
    source_name: str = ""


@dataclass(frozen=True)
class BinRow:
    index: int
    kind: str
    group: str
    ref: BinRef
    source: tuple[int, int, int]
    hits: int
    bins: int
    weight: int


@dataclass(frozen=True)
class EmptyItem:
    """functional-1 no-bins identifies an item, never a particular bin."""

    index: int
    instance: tuple[int, ...]
    point: int
    group: str
    kind: str
    label: str
    source: tuple[int, int, int]
    at_least: int


@dataclass(frozen=True)
class Coverage:
    design: str
    directives: tuple[Directive, ...]
    point_kinds: Counter
    unmeasured_kinds: Counter
    code: tuple[CodePoint, ...] | None = None  # None without the code part.
    code_kinds: tuple[str, ...] = ()
    code_scopes: tuple[str, ...] = ()
    sources: tuple[str, ...] | None = None
    bins: tuple[BinRow, ...] = ()
    incomplete_groups: frozenset[tuple[int, ...]] = frozenset()
    empty_items: tuple[EmptyItem, ...] = ()


def _incomplete_groups(doc: dict, bins: list[BinRow]) -> frozenset[tuple[int, ...]]:
    """Only explicit U5 selectors require a complete per-instance catalog.

    Compare the number of distinct in-range ordinals, without allocating
    arrays based on a size declared by the input file.
    """
    sizes = {tuple(row["id"]): row["items"] for row in doc["instances"]}
    items = {group: set() for group in sizes}
    invalid = set()
    points: dict[tuple[tuple[int, ...], int], list[BinRow]] = {}
    for row in bins:
        group, point = row.ref.instance, row.ref.point
        items[group].add(point)
        points.setdefault((group, point), []).append(row)
    for row in doc["unmeasured"]:
        group, point = tuple(row["instance"]), row["point"]
        if point in items[group] or row["bins"] != 0:
            invalid.add(group)
        items[group].add(point)
    for group, size in sizes.items():
        if len(items[group]) != size or any(i >= size for i in items[group]):
            invalid.add(group)
    for (group, _), rows in points.items():
        first = rows[0]
        total = first.bins
        indices = {row.ref.index for row in rows}
        if not total or len(indices) != len(rows) or sum(i < total for i in indices) != total:
            invalid.add(group)
        for row in rows:
            if ((row.kind == "coverpoint-default-bin") != (row.ref.index >= total)
                    or (row.kind == "cross-bin") != (first.kind == "cross-bin")
                    or row.bins != total or row.source != first.source or row.weight != first.weight
                    or row.ref.label != first.ref.label or row.ref.at_least != first.ref.at_least):
                invalid.add(group)
    return frozenset(invalid)


def check_coverage(coverage: InputFile) -> Coverage:
    """Check the coverage document and its counters (IN-02.3, IN-03)."""
    src = f"カバレッジ {coverage.text}"
    return _coverage_document(load_json(coverage.data, src), src)


def _coverage_document(doc: Any, src: str) -> Coverage:
    require_object(doc, src, None,
                   ("schema", "definitions", "design", "instances", "points", "unmeasured", "directives"),
                   allow_unknown=True)
    names = source_names(doc["sources"], src, "sources") if "sources" in doc else None
    if doc["schema"] != COVERAGE_SCHEMA:
        raise InputError(src, "schema", f"未知の版 {doc['schema']!r} です（{COVERAGE_SCHEMA} だけを受理します）")
    if doc["definitions"] != COVERAGE_DEFINITIONS:
        raise InputError(src, "definitions",
                         f"未知の定義 {doc['definitions']!r} です（{COVERAGE_DEFINITIONS} だけを受理します）")
    design = doc["design"]
    if type(design) is not str or not HEX64.fullmatch(design):
        raise InputError(src, "design", "小文字16進64桁の設計識別値ではありません")

    instances: dict[tuple[int, ...], str] = {}
    for i, row in enumerate(require_list(doc["instances"], src, "instances")):
        field_name = f"instances[{i}]"
        require_object(row, src, field_name, ("id", "type", "items", "percentage"),
                       allow_unknown=True)
        key = instance_id(row["id"], src, join(field_name, "id"))
        if key in instances:
            raise InputError(src, join(field_name, "id"), "インスタンス ID が重複しています")
        instances[key] = require_text(row["type"], src, join(field_name, "type"))
        require_uint(row["items"], src, join(field_name, "items"), limit=U32)
        percentage = row["percentage"]
        if type(percentage) not in (int, float) or not 0 <= percentage <= 100:
            raise InputError(src, join(field_name, "percentage"), "0〜100 の数ではありません")

    bins: list[BinRow] = []
    point_kinds: Counter = Counter()
    for i, row in enumerate(require_list(doc["points"], src, "points")):
        field_name = f"points[{i}]"
        require_object(row, src, field_name,
                       ("instance", "point", "bin", "kind", "label", "source", "bins", "at_least", "weight",
                        "hits"), allow_unknown=True)
        kind = _bin_row(row, src, field_name, instances, POINT_KINDS, names)
        require_uint(row["bin"], src, join(field_name, "bin"), limit=U32)
        require_uint(row["hits"], src, join(field_name, "hits"))
        group = tuple(row["instance"])
        # Older SIR files can lack names. Their rows are still counted
        # outside the plan, but cannot match a named U5 bin.
        name = row.get("name", "")
        if not isinstance(name, str):
            raise InputError(src, join(field_name, "name"), "文字列ではありません")
        ref = BinRef(group, row["point"], row["bin"], row["label"], name, row["at_least"])
        bins.append(BinRow(i, kind, instances[group], ref, tuple(row["source"]),
                           row["hits"], row["bins"], row["weight"]))
        point_kinds[kind] += 1

    unmeasured_kinds: Counter = Counter()
    empty_items = []
    for i, row in enumerate(require_list(doc["unmeasured"], src, "unmeasured")):
        field_name = f"unmeasured[{i}]"
        require_object(row, src, field_name,
                       ("instance", "point", "kind", "label", "source", "bins", "at_least", "weight",
                        "reason"), allow_unknown=True)
        kind = _bin_row(row, src, field_name, instances, UNMEASURED_KINDS, names)
        require_text(row["reason"], src, join(field_name, "reason"))
        if row["reason"] == "no-bins" and row["bins"] == 0:
            group = tuple(row["instance"])
            empty_items.append(EmptyItem(i, group, row["point"], instances[group], kind, row["label"],
                                         tuple(row["source"]), row["at_least"]))
        unmeasured_kinds[kind] += 1

    directives: list[Directive] = []
    seen: set[tuple[str, str, tuple[int, ...]]] = set()
    for i, row in enumerate(require_list(doc["directives"], src, "directives")):
        field_name = f"directives[{i}]"
        if type(row) is not dict:
            raise InputError(src, field_name, "JSON のオブジェクトではありません")
        kind = row.get("kind")
        if not isinstance(kind, str) or kind not in COUNTER_NAMES:
            raise InputError(src, join(field_name, "kind"), f"未知の種類 {kind!r} です")
        counters = COUNTER_NAMES[kind]
        require_object(row, src, field_name, ("kind", "name", "source") + counters, allow_unknown=True)
        name = require_text(row["name"], src, join(field_name, "name"))
        source = _source(row["source"], src, join(field_name, "source"), names)
        counts = {key: require_uint(row[key], src, join(field_name, key)) for key in counters}
        _check_counters(kind, counts, src, field_name)
        key = (kind, name, source)
        if key in seen:
            raise InputError(src, field_name, f"同じ種類・名前・位置の行が重複しています（{name}）")
        seen.add(key)
        directives.append(Directive(i, kind, name, source, counts))

    code, code_kinds, code_scopes = _check_code(doc["code"], src, names) if "code" in doc else (None, (), ())
    return Coverage(design, tuple(directives), point_kinds, unmeasured_kinds, code, code_kinds, code_scopes,
                    names, tuple(bins), _incomplete_groups(doc, bins), tuple(empty_items))


def _check_code(value: Any, src: str, names: tuple[str, ...] | None
                ) -> tuple[tuple[CodePoint, ...], tuple[str, ...], tuple[str, ...]]:
    """The code part of a --code-coverage run (kirimasim ASSERTION_COVERAGE_SPEC, P12 M1 to M5)."""
    code = require_object(value, src, "code", ("definitions", "kinds", "scopes", "points", "unmeasured"),
                          allow_unknown=True)
    kinds = tuple(require_text(k, src, f"code.kinds[{i}]") for i, k in enumerate(require_list(code["kinds"], src,
                                                                                               "code.kinds")))
    if not kinds or len(set(kinds)) != len(kinds) or any(k not in CODE_KINDS for k in kinds):
        raise InputError(src, "code.kinds", f"種類の並び {list(kinds)!r} が正しくありません")
    definitions = code["definitions"]
    expected = f"code-{max(CODE_DEFINITIONS[k] for k in kinds)}"
    if definitions != expected:
        raise InputError(src, "code.definitions", f"{definitions} は種類 {', '.join(kinds)} と合いません"
                                                  f"（{expected} のはずです）")
    scopes = tuple(require_text(s, src, f"code.scopes[{i}]")
                   for i, s in enumerate(require_list(code["scopes"], src, "code.scopes")))
    rows: list[CodePoint] = []
    seen: set[tuple[str, str, tuple[int, int, int], int]] = set()
    for part, counted in (("points", True), ("unmeasured", False)):
        for i, row in enumerate(require_list(code[part], src, f"code.{part}")):
            field_name = f"code.{part}[{i}]"
            last = "count" if counted else "reason"
            require_object(row, src, field_name, ("kind", "instance", "source", "ordinal", "arm", last),
                           allow_unknown=True)
            if ("reason" if counted else "count") in row:
                raise InputError(src, field_name, "count と reason は同時に指定できません")
            kind = row["kind"]
            if kind not in kinds:
                raise InputError(src, join(field_name, "kind"), f"選択されていない種類 {kind!r} です")
            instance = row["instance"]
            if type(instance) is not str:
                raise InputError(src, join(field_name, "instance"), "文字列ではありません")
            if not instance and (counted or row["reason"] != "no-instance"):
                raise InputError(src, join(field_name, "instance"), "空のパスは理由 no-instance の未計測の行だけです")
            if instance and scopes and not any(instance == s or instance.startswith(s + ".") for s in scopes):
                raise InputError(src, join(field_name, "instance"), f"{instance} は code.scopes の外です")
            source = _source(row["source"], src, join(field_name, "source"), names)
            ordinal = require_uint(row["ordinal"], src, join(field_name, "ordinal"), limit=U32)
            if type(row["arm"]) is not str:
                raise InputError(src, join(field_name, "arm"), "文字列ではありません")
            if kind == "toggle" and (TOGGLE_ARM.match(row["arm"]) is None if counted else row["arm"] != ""):
                raise InputError(src, join(field_name, "arm"),
                                 "toggle の arm は、計測した行なら rise@<ビット> か fall@<ビット>、未計測の行なら空です")
            key = (kind, instance, source, ordinal)
            if key in seen:
                raise InputError(src, field_name, f"同じ種類・インスタンス・位置・番号の行が重複しています（{instance}）")
            seen.add(key)
            count = require_uint(row["count"], src, join(field_name, "count")) if counted else None
            reason = None if counted else require_text(row["reason"], src, join(field_name, "reason"))
            if kind in ("expression", "fsm"):
                _check_extended_arm(kind, row["arm"], reason, instance, src, field_name)
            rows.append(CodePoint(len(rows), kind, instance, source, ordinal, row["arm"], count, reason,
                                  names[source[0]] if names is not None else ""))
    return tuple(rows), kinds, scopes


def _check_extended_arm(kind: str, arm: str, reason: str | None, instance: str, src: str, field: str) -> None:
    """Preserve short-circuit skips and state transitions as distinct measurements."""
    if reason is None:
        valid = bool(EXPRESSION_ARM.fullmatch(arm)) if kind == "expression" else fsm_arm(arm)
    else:
        reasons = EXPRESSION_REASONS if kind == "expression" else FSM_REASONS
        if reason not in reasons or (reason == "no-instance" and instance):
            raise InputError(src, join(field, "reason"), f"{kind} の未計測の理由 {reason!r} が不正です")
        valid = bool(TERM.fullmatch(arm)) if reason == "constant" else arm == ""
    if not valid:
        raise InputError(src, join(field, "arm"), f"{kind} の arm {arm!r} が計測の種類・理由に合いません")


def _bin_row(row: dict[str, Any], src: str, field_name: str, instances: dict, kinds: tuple[str, ...],
             names: tuple[str, ...] | None) -> str:
    if instance_id(row["instance"], src, join(field_name, "instance")) not in instances:
        raise InputError(src, join(field_name, "instance"), "instances にないインスタンスです")
    kind = row["kind"]
    if kind not in kinds:
        raise InputError(src, join(field_name, "kind"), f"未知の種類 {kind!r} です")
    require_uint(row["point"], src, join(field_name, "point"), limit=U32)
    if type(row["label"]) is not str:
        raise InputError(src, join(field_name, "label"), "文字列ではありません")
    _source(row["source"], src, join(field_name, "source"), names)
    for key in ("bins", "at_least", "weight"):
        require_uint(row[key], src, join(field_name, key), limit=U32)
    return kind


def _source(value: Any, src: str, field_name: str, names: tuple[str, ...] | None) -> tuple[int, int, int]:
    items = require_list(value, src, field_name)
    if len(items) != 3:
        raise InputError(src, field_name, "ファイル番号・行・列の3整数ではありません")
    position = tuple(require_uint(n, src, f"{field_name}[{k}]", limit=U32) for k, n in enumerate(items))
    if names is not None and position[0] >= len(names):
        raise InputError(src, f"{field_name}[0]", "sources の範囲外です")
    return position  # type: ignore[return-value]


def _check_counters(kind: str, counts: dict[str, int], src: str, field_name: str) -> None:
    """Reject contradictory counters before classifying (IN-03, plan review R16)."""
    attempts = counts["attempts"]
    if kind == "cover-property":
        successes, vacuous = counts["successes"], counts["vacuous"]
        if attempts == 0 and (successes or vacuous):
            raise InputError(src, field_name,
                             f"カウンターが矛盾しています（attempts=0 なのに successes={successes}、vacuous={vacuous}）")
        # successes and vacuous are separate counters: never subtract one from the other.
        if successes + vacuous > attempts:
            raise InputError(src, field_name,
                             f"カウンターが矛盾しています（successes {successes} と vacuous {vacuous} の和が"
                             f" attempts {attempts} を超えます）")
    elif attempts == 0 and counts["matches"]:
        raise InputError(src, field_name,
                         f"カウンターが矛盾しています（attempts=0 なのに matches={counts['matches']}）")


# ------------------------------------------------------------- classification


@dataclass
class PointResult:
    target: Target
    scan: str
    reason: str | None = None
    directive: Directive | None = None
    warnings: list[dict[str, Any]] = field(default_factory=list)
    detail: str | None = None
    code: CodePoint | None = None  # The matched row of a code target.
    bin_row: BinRow | None = None
    empty_item: EmptyItem | None = None


def classify(plan: Plan, coverage: Coverage, dut_name: str = "") -> tuple[list[PointResult], dict[str, Counter]]:
    """Classify each planned target and count the measurement items outside the plan."""
    results: list[PointResult] = []
    matched: set[int] = set()
    matched_code: set[int] = set()
    matched_bins: set[int] = set()
    matched_empty: set[int] = set()
    for target in plan.targets:
        # An old plan knows the source of a point directly in the DUT, but not
        # the file of an arbitrary child. Never index the command-line sources.
        expected = (plan.source_names[target.source[0]] if plan.source_names is not None else
                    dut_name if target.kind in DIRECTIVE_KINDS or target.name == plan.instance else "")
        result = (_classify_bin(target, coverage, expected) if target.bin_ref is not None
                  else _classify_code(target, coverage, expected) if target.kind in CODE_KINDS
                  else _classify_target(target, coverage, expected))
        if result.directive is not None:
            matched.add(result.directive.index)
        if result.code is not None:
            matched_code.add(result.code.index)
        if result.bin_row is not None:
            matched_bins.add(result.bin_row.index)
        if result.empty_item is not None:
            matched_empty.add(result.empty_item.index)
        results.append(result)
    code = [r for r in coverage.code or () if r.index not in matched_code]
    unselected = {
        "directives": Counter(d.kind for d in coverage.directives if d.index not in matched),
        "points": coverage.point_kinds - Counter(coverage.bins[i].kind for i in matched_bins),
        "unmeasured": coverage.unmeasured_kinds - Counter(e.kind for e in coverage.empty_items
                                                          if e.index in matched_empty),
        "code": Counter(r.kind for r in code if r.count is not None),
        "code_unmeasured": Counter(r.kind for r in code if r.count is None),
    }
    for group in ("code", "code_unmeasured"):
        for kind in coverage.code_kinds:
            unselected[group].setdefault(kind, 0)
    return results, unselected


def check_code_selection(run: SimulationRun, coverage: Coverage, src: str) -> None:
    """The code part is there exactly when the run asked for it, with the same kinds (IN-02.3)."""
    if not run.code_kinds and coverage.code is not None:
        raise InputError(src, "code", "--code-coverage のない実行のカバレッジに code があります")
    if run.code_kinds and coverage.code is None:
        raise InputError(src, "code", f"--code-coverage={','.join(run.code_kinds)} の実行なのに code がありません")
    if set(run.code_kinds) != set(coverage.code_kinds):
        raise InputError(src, "code.kinds", f"{', '.join(coverage.code_kinds)} で、実行の --code-coverage="
                                            f"{','.join(run.code_kinds)} と違います")
    # Without --coverage-scope kirimasim lists every root of the design, which the args do not name.
    # With it, kirimasim keeps the outermost of nested or repeated scopes (tb.dut and tb give tb).
    roots = {s for s in run.code_scopes if not any(s.startswith(o + ".") for o in run.code_scopes)}
    if run.code_scopes and roots != set(coverage.code_scopes):
        raise InputError(src, "code.scopes", f"{list(coverage.code_scopes)!r} で、実行の --coverage-scope "
                                             f"{list(run.code_scopes)!r} と違います")


def _by_source[T: (CodePoint, Directive)](rows: list[T], coverage: Coverage, expected: str) -> list[T]:
    """Exclude only positively different files. An unnamed twin is still ambiguous."""
    names = coverage.sources
    if not expected or names is None:
        return rows
    return [r for r in rows if names[r.source[0]] in ("", expected)]


def _classify_bin(target: Target, coverage: Coverage, expected: str) -> PointResult:
    """Use the construction ID, point and bin ordinals together. Cross hits come from the cross itself."""
    ref = target.bin_ref
    assert ref is not None
    matching = [row for row in coverage.bins if row.ref.key == ref.key]
    where = f"{target.name} の {ref.label} の bin {ref.name}"
    if not matching:
        empty = [e for e in coverage.empty_items if e.instance == ref.instance and e.point == ref.point]
        if len(empty) == 1 and ref.instance not in coverage.incomplete_groups:
            item = empty[0]
            if (item.group == target.name and item.kind == target.kind and item.label == ref.label
                    and item.at_least == ref.at_least and coverage.sources
                    and coverage.sources[item.source[0]] == expected and item.source[1:] == target.source[1:]):
                return PointResult(target, UNSUPPORTED, UNMEASURED, empty_item=item,
                                   detail=f"{where} は項目に測定する bin がありません（no-bins）")
            return PointResult(target, MAPPING_ERROR, "BIN_DEFINITION_MISMATCH",
                               detail=f"{where} と未計測の項目の定義が異なります")
        return PointResult(target, MAPPING_ERROR, NOT_FOUND, detail=f"カバレッジに {where} がありません")
    if len(matching) != 1:
        return PointResult(target, MAPPING_ERROR, DUPLICATE_NAME, detail=f"{where} と同じインスタンス・番号の行が複数あります")
    row = matching[0]
    if row.kind != target.kind:
        return PointResult(target, MAPPING_ERROR, KIND_MISMATCH, detail=f"{where} の種類が {row.kind} です")
    if not coverage.sources or coverage.sources[row.source[0]] != expected or row.source[1:] != target.source[1:]:
        return PointResult(target, MAPPING_ERROR, SOURCE_MISMATCH, detail=f"{where} のファイル名か行・列が計画と違います")
    if ref.instance in coverage.incomplete_groups:
        return PointResult(target, MAPPING_ERROR, "BIN_DEFINITION_MISMATCH",
                           detail=f"{where} のインスタンスの項目数、ビンの番号か定義が整合しません")
    if row.group != target.name or row.ref != ref:
        return PointResult(target, MAPPING_ERROR, "BIN_DEFINITION_MISMATCH",
                           detail=f"{where} の型・ラベル・名前・必要回数を測定と照合できません"
                                  f"（{row.group}、{row.ref.label}、{row.ref.name!r}、{row.ref.at_least}回）")
    if row.kind == "coverpoint-default-bin":
        return PointResult(target, UNSUPPORTED, "DEFAULT_BIN", bin_row=row,
                           detail="default bin はヒット数を記録しますが、カバレッジ率の分母に入りません")
    return PointResult(target, HIT if row.hits >= ref.at_least else MISS, bin_row=row)


def _classify_code(target: Target, coverage: Coverage, expected: str) -> PointResult:
    """Match the full measurement identity before checking its arm and classifying the count."""
    where = f"{target.kind} {target.name} の行 {target.source[1]} 列 {target.source[2]} 番号 {target.ordinal}"
    if coverage.code is None:
        return PointResult(target, MAPPING_ERROR, NOT_FOUND,
                           detail="カバレッジに code がありません（--code-coverage のない実行です）")
    if target.kind not in coverage.code_kinds:
        return PointResult(target, MAPPING_ERROR, NOT_FOUND,
                           detail=f"この実行は {target.kind} を計測していません（{', '.join(coverage.code_kinds)}）")
    same = [r for r in coverage.code if (r.kind, r.instance, r.source[1:], r.ordinal)
            == (target.kind, target.name, target.source[1:], target.ordinal)]
    matching = _by_source(same, coverage, expected)
    if same and not matching:
        return PointResult(target, MAPPING_ERROR, SOURCE_MISMATCH, detail=f"{where} のファイルが {expected} と違います")
    if len(matching) > 1:
        # Two files with the same line and column: only the file number tells them apart, and the file
        # number is not stable (IN-04), so the plan cannot pick one (an included file, for example).
        return PointResult(target, MAPPING_ERROR, DUPLICATE_NAME,
                           detail=f"{where} の行が {len(matching)} 個あり、ファイル名で区別できません")
    if not matching:
        return PointResult(target, MAPPING_ERROR, NOT_FOUND, detail=f"カバレッジに {where} の点がありません")
    row = matching[0]
    if row.arm != target.arm:
        return PointResult(target, MAPPING_ERROR, ARM_MISMATCH,
                           detail=f"{where} の arm が {row.arm!r} で、計画の {target.arm!r} と違います")
    result = PointResult(target, "", code=row)
    if coverage.sources is None and row.source[0] != target.source[0]:
        result.warnings.append({"code": SOURCE_FILE_NUMBER_CHANGED,
                                "plan": target.source[0], "coverage": row.source[0]})
    if row.count is None:
        result.scan, result.reason = UNSUPPORTED, UNMEASURED
        result.detail = f"kirimasim はこの点を計測していません（理由 {row.reason}）。未達には数えません"
    else:
        result.scan = HIT if row.count > 0 else MISS
    return result


def _classify_target(target: Target, coverage: Coverage, expected: str) -> PointResult:
    if target.kind not in DIRECTIVE_KINDS:
        # A bin row has no full hierarchical name to match: its covergroup
        # instance is an opaque id. U0 cannot tell which rows the target
        # selects, so they stay in the unselected counts (spec IN-03).
        return PointResult(
            target, UNSUPPORTED, UNSUPPORTED_KIND,
            warnings=[{"code": UNSELECTED_MAY_INCLUDE_TARGET, "kind": target.kind}],
            detail=f"{target.kind} は U0 の解析対象外です",
        )
    same_name = [d for d in coverage.directives if d.name == target.name]
    if not same_name:
        return PointResult(target, MAPPING_ERROR, NOT_FOUND,
                           detail=f"カバレッジに {target.name} の行がありません")
    same_kind = [d for d in same_name if d.kind == target.kind]
    if not same_kind:
        kinds = ", ".join(sorted({d.kind for d in same_name}))
        return PointResult(target, MAPPING_ERROR, KIND_MISMATCH,
                           detail=f"{target.name} の種類が {kinds} で、計画の {target.kind} と違います")
    same_kind = _by_source(same_kind, coverage, expected)
    if not same_kind:
        return PointResult(target, MAPPING_ERROR, SOURCE_MISMATCH,
                           detail=f"{target.name} のファイルが {expected} と違います")
    if len(same_kind) > 1:
        return PointResult(target, MAPPING_ERROR, DUPLICATE_NAME,
                           detail=f"{target.kind} {target.name} の行が {len(same_kind)} 個あります")
    row = same_kind[0]
    if row.source[1:] != target.source[1:]:
        return PointResult(
            target, MAPPING_ERROR, SOURCE_MISMATCH,
            detail=(f"{target.name} の位置が行 {row.source[1]} 列 {row.source[2]} で、"
                    f"計画の行 {target.source[1]} 列 {target.source[2]} と違います"),
        )
    result = PointResult(target, "", directive=row)
    if coverage.sources is None and row.source[0] != target.source[0]:
        # The file number is opaque: it follows the whole design (plan review R1).
        result.warnings.append({"code": SOURCE_FILE_NUMBER_CHANGED,
                                "plan": target.source[0], "coverage": row.source[0]})
    if target.kind != SUPPORTED_KIND:
        result.scan, result.reason = UNSUPPORTED, UNSUPPORTED_KIND
        result.detail = f"{target.kind} は U0 の解析対象外です"
        return result
    counts = row.counts
    if counts["successes"] > 0:
        result.scan = HIT
    elif counts["attempts"] > 0:
        result.scan = MISS
        if counts["vacuous"] > 0:
            result.warnings.append({"code": VACUOUS_SUCCESSES_ONLY, "vacuous": counts["vacuous"]})
    else:
        result.scan, result.reason = NO_ATTEMPT, NO_ATTEMPT
        result.detail = "試行が0回です。クロック、無効化、実行時間、計測設定を調べてください（除外できません）"
    return result
