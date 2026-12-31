"""Running the two bounded checkers and checking their reports (spec BMC-01).

Both CLIs take ``TOP DEPTH SOURCE.sv NEW_DIR`` and write ``report.json`` in
the common format ``kirimasim-formal/1`` of kirimasim-formal-tests. The
dialects differ in a few fields, which ``Backend`` describes:

- the fork (``informal``) reports ``assumption_depth_raw`` (zero is ambiguous
  without ``legal_samples``), gives a witness as a VCD file, and never says a
  cover was searched completely: a miss is INCONCLUSIVE;
- the native checker (``native``) reports ``first_illegal`` only when the
  legal paths end, gives a witness as ``trace`` in the report, and says
  NOT_REACHED when it examined every sample up to the depth.

UNR checks the header, the exit code, the assumptions and the property
inventory before it uses any result, and never reads a missing or broken
report as a bounded miss.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import procs
from .errors import EXIT_FAILURE, EXIT_INPUT, EXIT_UNDECIDED
from .jsonutil import JsonError, load_json_strict
from .plan import INDEX, PROPERTY, NativeBudget

REPORT_SCHEMA = "kirimasim-formal/1"
LABEL = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
MEMORY_WORD = re.compile(PROPERTY.pattern + INDEX)
STATUS_EXIT = {"BOUNDED_SAFE": 0, "COVERED": 0, "FAILED": 1, "INCONSISTENT": 2, "INCONCLUSIVE": 4}
UNKNOWN_SOURCES = {"memory", "literal", "last_writer", "before_start", "comparison", "read_before_change",
                   "read_after_change", "held", "glitch", "no_glitch", "floating", "conflict"}


def _state_name(name: str, signal: dict[str, Any] | None) -> bool:
    """Only state may live below the DUT. Legacy scalar traces have no inventory.

    A word becomes a probe in the replay source, so require explicit metadata.
    """
    if signal is not None and signal.get("kind") != "state":
        return False
    if not (PROPERTY.fullmatch(name) or (signal is not None and MEMORY_WORD.fullmatch(name))):
        return False
    return all(-(2**31) <= int(index[1:-1]) < 2**31 for index in re.findall(INDEX, name))


@dataclass(frozen=True)
class Backend:
    name: str
    command: str            # The executable's name, for the records.
    variable: str           # The environment variable that names it.
    option: str             # The command-line option that names it.
    companions: tuple[str, ...]  # Files that must sit next to the executable.
    cover_statuses: tuple[str, ...]
    witness: str            # "vcd" or "trace".
    legality: str           # "assumption_depth_raw" or "first_illegal".
    # The checker's fixed internal budget (spec BMC-01, constraints table).
    # The plan's timeout_s only stops the run from outside; it cannot extend these.
    internal_budget: dict[str, int]
    complete_miss: str | None  # The cover status that means "searched every sample, none".


INFORMAL = Backend(
    name="informal", command="kirimasim-formal", variable="FORK", option="--informal",
    companions=("informal",), cover_statuses=("COVERED", "INCONCLUSIVE"), witness="vcd",
    legality="assumption_depth_raw", internal_budget={"per_property_s": 3, "prove_total_s": 25},
    complete_miss=None,
)
NATIVE = Backend(
    name="native", command="kirimasim-formal-native", variable="NATIVE", option="--native",
    companions=(), cover_statuses=("COVERED", "NOT_REACHED", "INCONCLUSIVE"), witness="trace",
    legality="first_illegal", internal_budget={"per_query_s": 3},
    complete_miss="NOT_REACHED",
)
BACKENDS = {b.name: b for b in (INFORMAL, NATIVE)}
ASSERT_STATUSES = ("FAILED", "BOUNDED_SAFE", "INCONCLUSIVE")


@dataclass(frozen=True)
class Problem:
    """A run-level outcome that decides every point of the run."""

    verdict: str
    reason: str
    exit_code: int
    message: str


@dataclass
class BackendRun:
    backend: Backend
    directory: Path  # The checker's NEW_DIR.
    execution: procs.Execution | None = None
    report: dict[str, Any] | None = None
    status: str | None = None
    properties: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    problem: Problem | None = None
    native_budget: NativeBudget | None = None

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "status": self.status,
            "exit_code": self.execution.returncode if self.execution else None,
            "timed_out": self.execution.timed_out if self.execution else False,
            "internal_budget": self.native_budget.record() if self.native_budget else dict(self.backend.internal_budget),
        }
        if self.report and self.status:
            if self.backend.name == "informal":
                out["legal_samples"] = _fork_prefix(self.report)
                if "sample0_check" in self.report:
                    out["sample0_check"] = self.report["sample0_check"]
            elif self.status == "INCONSISTENT":
                out["first_illegal"] = self.report["first_illegal"]
        if self.native_budget and self.report and self.status:
            out["versions"] = self.report["versions"]
            if "stop_reason" in self.report:
                out["stop_reason"] = self.report["stop_reason"]
            if self.native_budget.antecedents:
                # Keep diagnostic traces in the original report. They have
                # not been replayed and must not become coverage witnesses.
                out["antecedents"] = {
                    pid: {k: v for k, v in prop["antecedent"].items() if k != "trace"}
                    for (_, pid), prop in self.properties.items() if "antecedent" in prop
                }
        if self.problem:
            out["problem"] = {"verdict": self.problem.verdict, "reason": self.problem.reason,
                              "message": self.problem.message}
        return out


def run(backend: Backend, executable: Path, top: str, depth: int, source: Path, evidence: Path,
        timeout_s: int, native_budget: NativeBudget | None = None, *,
        sources: tuple[str, ...] = (), compilation: str | None = None) -> BackendRun:
    """Run one checker into ``evidence/<backend>`` and check what it wrote."""
    directory = evidence / backend.name
    argv = [str(executable), top, str(depth), str(source), str(directory)]
    display = [backend.command, top, str(depth), "<formal.source>", backend.name]
    if sources:
        assert backend.name == "native" and compilation in ("file-units", "single-unit")
        argv[3] = display[3] = sources[0]
        flags = ["--single-unit"] if compilation == "single-unit" else []
        for name in sources[1:]:
            flags.extend(["--source", name])
        argv += flags
        display += flags
    if native_budget:
        assert backend.name == "native"
        argv += native_budget.arguments()
        display += native_budget.arguments()
    result = BackendRun(backend, directory, native_budget=native_budget)
    result.execution = procs.run(argv, evidence, timeout_s, evidence / "stdout.txt",
                                 evidence / "stderr.txt", display)
    result.problem = _check(result, top, depth)
    if sources and result.report and (result.problem is None or result.problem.verdict == "INCONSISTENT"):
        if result.report.get("sources") != list(sources) or result.report.get("compilation") != compilation:
            result.problem = Problem("UNSUPPORTED", "SOURCE_SET_UNCONFIRMED", EXIT_UNDECIDED,
                                     "検証器が読んだファイルの順序・コンパイル単位を確認できません")
    unsafe = remove_unsafe(directory)
    if unsafe:
        result.problem = Problem(
            "ERROR", "EVIDENCE_UNSAFE", EXIT_FAILURE,
            f"検証器の出力先に通常のファイルでないもの（{', '.join(unsafe)}）がありました。"
            "出力先の外を指すおそれがあるので消し、この実行の結果を使いません")
    return result


def remove_unsafe(directory: Path) -> list[str]:
    """Delete links and special files under the checker's directory; return their paths.

    The evidence is published as plain files: a link could point a reader
    outside the output, so none is kept or followed.
    """
    found: list[str] = []
    if directory.is_symlink():
        directory.unlink()
        return ["."]
    if not directory.is_dir():
        return found
    for path in sorted(directory.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            found.append(path.relative_to(directory).as_posix())
            path.unlink()
    return found


def _check(run: BackendRun, top: str, depth: int) -> Problem | None:
    execution = run.execution
    assert execution is not None
    if execution.timed_out:
        return Problem("INCONCLUSIVE", "TIMEOUT", EXIT_UNDECIDED,
                       "計画の timeout_s で打ち切りました。打ち切る前の結果は使いません")
    rc = execution.returncode
    report_path = run.directory / "report.json"
    if rc == 3:
        return Problem("ERROR", "BACKEND_FAILED", EXIT_FAILURE,
                       "検証器が実行エラー（終了値3）で終わりました。stderr.txt を見てください")
    if rc not in STATUS_EXIT.values():
        return Problem("ERROR", "BACKEND_FAILED", EXIT_FAILURE, f"検証器の終了値 {rc} は想定外です")
    if not report_path.is_file():
        if rc == 2:
            # Input errors and designs outside the scope end with 2 and no report.
            return Problem("UNSUPPORTED", "BACKEND_REJECTED_INPUT", EXIT_UNDECIDED,
                           "検証器が入力を受け付けませんでした（終了値2、report.json なし）。"
                           "未対応の構文や未解決のモジュールがないか stderr.txt を見てください")
        return Problem("ERROR", "REPORT_MISSING", EXIT_FAILURE,
                       f"検証器が終了値 {rc} で report.json を書いていません")
    try:
        report = load_json_strict(report_path.read_bytes())
    except (OSError, JsonError) as error:
        return Problem("ERROR", "REPORT_INVALID", EXIT_FAILURE, f"report.json を読めません（{error}）")
    run.report = report
    message = _check_report(run, report, top, depth, rc)
    if message:
        return Problem("ERROR", "REPORT_INVALID", EXIT_FAILURE, message)
    if run.status == "INCONSISTENT":
        count = _fork_prefix(report) if run.backend.name == "informal" else report["first_illegal"]
        if count is None:
            detail = "サンプル1以降に仮定を満たす経路がありません。サンプル0の可否は未確定です"
        elif count == 0:
            detail = "サンプル0から仮定を満たす経路がありません"
        else:
            detail = f"仮定を満たす経路がサンプル {count - 1} の後で途切れます"
        return Problem("INCONSISTENT", "LEGAL_PATHS_END", EXIT_INPUT,
                       f"{detail}（{run.backend.legality}={report[run.backend.legality]}）。"
                       "仮定を点検してください。矛盾より前の到達例があれば検査して証拠に残します")
    return None


def _fork_prefix(report: dict[str, Any]) -> int | None:
    """Legal sample count. The old raw zero alone cannot distinguish 0 from 1."""
    raw = report["assumption_depth_raw"]
    return raw + 1 if raw else report.get("legal_samples")


def _check_legality(backend: Backend, report: dict[str, Any], status: str, depth: int) -> str | None:
    if backend.legality == "assumption_depth_raw":
        raw = report.get("assumption_depth_raw")
        if type(raw) is not int or not 0 <= raw <= depth - 1:
            return f"assumption_depth_raw {raw!r} が 0〜{depth - 1} の整数ではありません"
        if (status == "INCONSISTENT") != (raw < depth - 1):
            return f"status {status} と assumption_depth_raw {raw} が対応しません"
        if "legal_samples" not in report and "sample0_check" not in report:
            return None  # Legacy fork.
        count = report.get("legal_samples")
        if "legal_samples" not in report or (count is not None and type(count) is not int):
            return "legal_samples が整数または null ではありません"
        if raw:
            if count != raw + 1 or "sample0_check" in report:
                return "legal_samples または sample0_check が assumption_depth_raw と対応しません"
        else:
            probes = {0: {"status": "IMPOSSIBLE"}, 1: {"status": "LEGAL", "vcd": "work/kf_sample0.vcd"},
                      None: {"status": "INCONCLUSIVE"}}
            if count not in probes or report.get("sample0_check") != probes[count]:
                return "legal_samples と sample0_check が対応しません"
        return None
    present = "first_illegal" in report
    if present != (status == "INCONSISTENT"):
        return "first_illegal は status が INCONSISTENT のときだけ、必ず書かれるはずです"
    if present:
        value = report["first_illegal"]
        if type(value) is not int or not 0 <= value <= depth - 1:
            return f"first_illegal {value!r} が 0〜{depth - 1} の整数ではありません"
    return None


def check_signals(signals: Any, *, allow_memory: bool = False) -> str | None:
    """Validate the optional 0.3 signal table, including declared index direction."""
    if not isinstance(signals, dict):
        return "signals がオブジェクトではありません"
    memories = {}
    for name, signal in signals.items():
        if not isinstance(signal, dict):
            return f"signals の信号 {name!r} が不正です"
        width, left, right = (signal.get(k) for k in ("width", "left", "right"))
        if (any(type(n) is not int for n in (width, left, right)) or width != abs(left - right) + 1
                or type(signal.get("signed")) is not bool):
            return f"signals.{name} の幅、添字または signed が不正です"
        if "kind" in signal and signal["kind"] not in ("input", "state"):
            return f"signals.{name}.kind は input か state です"
        if not LABEL.fullmatch(name):
            if not allow_memory or not _state_name(name, signal):
                return f"signals の信号 {name!r} が不正です"
            if not MEMORY_WORD.fullmatch(name):
                continue
            base = name.rpartition("[")[0]
            if base in signals:
                return f"signals の配列名または添字 {name!r} が不正です"
            shape = (left, right, signal["signed"])
            if memories.setdefault(base, shape) != shape:
                return f"signals の配列 {base} の要素の型がそろっていません"
    if len({"kind" in s for s in signals.values()}) > 1:
        return "signals の一部だけに kind があります"
    return None


def inputs_match(signals: dict[str, Any], clock: str, planned: dict[str, int]) -> bool:
    """Compare native's signal table with the planned non-clock inputs."""
    declared = {n: s["width"] for n, s in signals.items()
                if s.get("kind") == "input" or ("kind" not in s and n in planned)}
    return planned == declared and all(n.partition("[")[0] != clock for n in signals)


def check_details(report: dict[str, Any], query_ms: int, total_s: int | None) -> str | None:
    """Native records the effective options and solver versions in a detailed run."""
    budget = report.get("budget")
    if (not isinstance(budget, dict) or type(budget.get("query_timeout_ms")) is not int
            or type(budget.get("total_timeout_s")) is not type(total_s)
            or budget != {"query_timeout_ms": query_ms, "total_timeout_s": total_s}):
        return "budget が検査器に指定した時間予算と一致しません"
    versions = report.get("versions")
    if not isinstance(versions, dict) or not all(isinstance(versions.get(k), str) and versions[k].strip()
                                                for k in ("native", "slang", "z3")):
        return "versions に native、slang、z3 の版がありません"
    return None


def _check_trace(trace: Any, sample: int, signals: dict[str, Any] | None = None) -> str | None:
    if not isinstance(trace, list) or len(trace) != sample + 1:
        return f"trace がサンプル0〜{sample} の {sample + 1} 個の配列ではありません"
    names = None
    for t, row in enumerate(trace):
        if not isinstance(row, dict) or not row:
            return f"trace[{t}] が空でないオブジェクトではありません"
        if signals is not None and row.keys() != signals.keys():
            return f"trace[{t}] の信号が signals と違います"
        if names is None:
            names = row.keys()
        elif row.keys() != names:
            return f"trace[{t}] の信号が trace[0] と違います"
        for name, value in row.items():
            if not LABEL.fullmatch(name) and not _state_name(name, signals[name] if signals is not None else None):
                return f"trace[{t}] の信号名 {name!r} が不正です"
            width = 1 if signals is None else signals[name]["width"]
            if width > 1:
                if not isinstance(value, str) or len(value) != width or not re.fullmatch("[01]+", value):
                    return f"trace[{t}].{name} が幅 {width} の2進文字列ではありません"
            elif type(value) is not int or value not in (0, 1):
                return f"trace[{t}].{name} が0か1の整数ではありません（{value!r}）"
    return None


def _valid_unknown_reads(reads: Any, sample: int) -> bool:
    """Witness-dependent choices reported by native. Never treat them as input stimulus."""
    if not isinstance(reads, list) or not reads:
        return False
    for read in reads:
        if not isinstance(read, dict) or type(read.get("sample")) is not int or not 0 <= read["sample"] <= sample:
            return False
        kinds = read.keys() - {"sample"}
        if len(kinds) != 1 or not kinds <= UNKNOWN_SOURCES:
            return False
        value = read[next(iter(kinds))]
        if not isinstance(value, str) or not value or ("memory" in read and not PROPERTY.fullmatch(value)):
            return False
    return True


def _progress_error(prop: dict[str, Any], report: dict[str, Any], depth: int, *, diagnostic: bool = False) -> str | None:
    """A checked prefix is useful even if a later query stopped the search."""
    checked, reason = prop.get("checked_samples"), prop.get("reason")
    if type(checked) is not int or not 0 <= checked <= report.get("first_illegal", depth):
        return "checked_samples が合法なサンプルの範囲にありません"
    if prop["status"] in ("COVERED", "FAILED"):
        if reason != "witness" or checked != prop["sample"] + 1:
            return "証拠の時点と reason または checked_samples が合いません"
    elif prop["status"] in ("NOT_REACHED", "BOUNDED_SAFE"):
        if reason != "bound_exhausted" or checked != depth:
            return "探索完了には reason=bound_exhausted と深さ分の checked_samples が必要です"
    elif checked == depth:
        return "未決着なのに checked_samples が深さと同じです"
    elif reason == "inconsistent":
        if checked != report.get("first_illegal"):
            return "仮定が矛盾した時点と checked_samples が合いません"
    elif reason == "total_timeout":
        # The optional second pass can run out of time after all ordinary
        # properties have been decided. Only the first pass sets stop_reason.
        if diagnostic and report["budget"]["total_timeout_s"] is None:
            return "前件検査の全体予算が設定されていません"
        if not diagnostic and report.get("stop_reason") != reason:
            return "全体予算の打ち切りに stop_reason がありません"
    elif reason not in ("query_timeout", "unknown"):
        return "未決着の reason が不正です"
    return None


def _antecedent_error(prop: dict[str, Any], report: dict[str, Any], depth: int) -> str | None:
    """The diagnostic pass counts completion edges, including a delayed consequent."""
    item = prop["antecedent"]
    if not isinstance(item, dict) or item.get("status") not in ("REACHED", "NOT_REACHED", "INCONCLUSIVE"):
        return "前件の status が不正です"
    keys = {"status", "reason", "checked_samples"}
    reached = item["status"] == "REACHED"
    if reached:
        keys.update(("sample", "completion_sample", "trace"))
    if set(item) != keys:
        return "前件の欄が status と合いません"
    progress = item
    if reached:
        start, end = item["sample"], item["completion_sample"]
        if type(start) is not int or type(end) is not int or not 0 <= start <= end < depth:
            return "前件と後件の時点が不正です"
        if error := _check_trace(item["trace"], end, report["signals"]):
            return error
        progress = dict(item, status="COVERED", sample=end)
    if error := _progress_error(progress, report, depth, diagnostic=True):
        return error
    # A multi-term consequent can fail at its first term while completion
    # of the full sequence lies beyond the bound. The two searches can also
    # use different legal paths, so their first samples are independent.
    return None


def _check_report(run: BackendRun, report: Any, top: str, depth: int, rc: int) -> str | None:
    """The header, exit code and properties of ``kirimasim-formal/1``; None when sound."""
    backend = run.backend
    if not isinstance(report, dict):
        return "report.json がオブジェクトではありません"
    required = ("schema", "backend", "top", "depth", "status", "assumptions", "properties")
    missing = [k for k in required if k not in report]
    if missing:
        return f"report.json に {', '.join(missing)} がありません"
    if report["schema"] != REPORT_SCHEMA:
        return f"schema が {report['schema']!r} です（{REPORT_SCHEMA} だけを受理します）"
    if report["backend"] != backend.name:
        return f"backend が {report['backend']!r} で、{backend.name!r} ではありません"
    if report["top"] != top:
        return f"top が {report['top']!r} で、計画の {top!r} と違います"
    if type(report["depth"]) is not int or report["depth"] != depth:
        return f"depth が {report['depth']!r} で、計画の {depth} と違います"
    status = report["status"]
    if not isinstance(status, str) or status not in STATUS_EXIT:
        return f"status {status!r} は知らない値です"
    if STATUS_EXIT[status] != rc:
        return f"status {status} と終了値 {rc} が対応しません"
    message = _check_legality(backend, report, status, depth)
    if message:
        return message
    witness_limit = depth
    if status == "INCONSISTENT":
        count = _fork_prefix(report) if backend.name == "informal" else report["first_illegal"]
        witness_limit = 1 if count is None else count
        if backend.name == "informal" and count == 1:
            path = run.directory / report["sample0_check"]["vcd"]
            try:
                if not path.is_file() or path.stat().st_size == 0:
                    return "sample0_check の VCD が空か見つかりません"
            except OSError:
                return "sample0_check の VCD を確認できません"
    assumptions = report["assumptions"]
    if not isinstance(assumptions, list) or any(
            type(a) is not str or not PROPERTY.fullmatch(a) for a in assumptions):
        return "assumptions がラベルの配列ではありません"
    if len(set(assumptions)) != len(assumptions):
        return "assumptions に重複があります"
    properties = report["properties"]
    if not isinstance(properties, list) or not properties:
        return "properties が空か、配列ではありません。空の結果を成功とは扱いません"
    allowed = {"cover": backend.cover_statuses, "assert": ASSERT_STATUSES}
    limits = run.native_budget
    if limits:
        if error := check_details(report, limits.query_timeout_ms, limits.total_timeout_s):
            return error
        if "signals" not in report:
            return "詳細報告に signals がありません"
        if "stop_reason" in report:
            stop = report["stop_reason"]
            if (stop not in ("query_timeout", "total_timeout", "unknown") or status == "INCONSISTENT"
                    or (stop == "total_timeout" and limits.total_timeout_s is None)):
                return "stop_reason が不正です"
    if backend.witness == "trace" and "signals" in report:
        problem = check_signals(report["signals"], allow_memory=True)
        if problem:
            return problem
        if limits and any("kind" not in signal for signal in report["signals"].values()):
            return "詳細報告の信号表に kind がありません"
    for i, prop in enumerate(properties):
        where = f"properties[{i}]"
        if not isinstance(prop, dict):
            return f"{where} がオブジェクトではありません"
        kind, pid, pstatus = prop.get("kind"), prop.get("id"), prop.get("status")
        if not isinstance(kind, str) or kind not in allowed:
            return f"{where}.kind {kind!r} は知らない値です"
        if type(pid) is not str or not PROPERTY.fullmatch(pid):
            return f"{where}.id {pid!r} がラベルでも、generate ブロックの名前を前に付けたラベルでもありません"
        if any(pid == other for _, other in run.properties) or pid in assumptions:
            return f"ラベル {pid} が重複しています"
        if pstatus not in allowed[kind]:
            return f"{where}（{pid}）の status {pstatus!r} は {backend.name} の {kind} の値ではありません"
        witness = pstatus in ("COVERED", "FAILED")
        extra = set(prop) - {"kind", "id", "status"} - ({"sample", backend.witness} if witness else set())
        if witness and backend.witness == "trace":
            extra.discard("unknown_reads")
        if limits:
            extra -= {"reason", "checked_samples"}
            if limits.antecedents and kind == "assert":
                extra.discard("antecedent")
        if extra:
            return f"{where}（{pid}）に知らない欄 {', '.join(sorted(extra))} があります"
        if witness:
            sample = prop.get("sample")
            if type(sample) is not int or not 0 <= sample < depth:
                return f"{where}（{pid}）の sample {sample!r} が 0〜{depth - 1} の範囲にありません"
            if sample >= witness_limit:
                return f"{where}（{pid}）の sample {sample} には仮定を満たす経路がありません"
            if backend.witness == "vcd":
                if prop.get("vcd") != f"work/{top}.{pid}.vcd":
                    return f"{where}（{pid}）の vcd {prop.get('vcd')!r} が work/{top}.{pid}.vcd ではありません"
            else:
                problem = _check_trace(prop.get("trace"), sample, report.get("signals"))
                if problem:
                    return f"{where}（{pid}）の {problem}"
                if "unknown_reads" in prop and not _valid_unknown_reads(prop["unknown_reads"], sample):
                    return f"{where}（{pid}）の unknown_reads が不正です"
        if limits and (problem := _progress_error(prop, report, depth)):
            return f"{where}（{pid}）の {problem}"
        if "antecedent" in prop and (problem := _antecedent_error(prop, report, depth)):
            return f"{where}（{pid}）の antecedent の {problem}"
        run.properties[(kind, pid)] = prop
    kinds = {k for k, _ in run.properties}
    statuses = {p["status"] for p in run.properties.values()}
    expected = ("INCONSISTENT" if status == "INCONSISTENT" else
                "FAILED" if "FAILED" in statuses else
                "INCONCLUSIVE" if statuses & {"INCONCLUSIVE", "NOT_REACHED"} or (limits and "stop_reason" in report) else
                "BOUNDED_SAFE" if "assert" in kinds else "COVERED")
    if status != expected:
        return f"全体の status {status} が各プロパティの結果（{expected} になるはず）と合いません"
    run.status = status
    return None


def check_inventory(run: BackendRun, assumptions: tuple[str, ...], covers: set[str],
                    labels: list[str]) -> Problem | None:
    """Compare the report with the plan and the simulation's list of covers.

    ``covers`` are the labels of every cover of the DUT in the coverage file,
    by path and selected or not; ``labels`` are the planned targets.
    """
    assert run.report is not None
    reported = list(run.report["assumptions"])
    if sorted(reported) != sorted(assumptions):
        return Problem("ERROR", "ASSUMPTIONS_MISMATCH", EXIT_FAILURE,
                       f"検証器が適用した仮定 {sorted(reported)} が計画の formal.assumptions "
                       f"{sorted(assumptions)} と違います")
    found = {pid for kind, pid in run.properties if kind == "cover"}
    if found != covers:
        missing, extra = sorted(covers - found), sorted(found - covers)
        parts = []
        if missing:
            parts.append(f"検証器の結果にない cover: {', '.join(missing)}")
        if extra:
            parts.append(f"シミュレーションのカバレッジにない cover: {', '.join(extra)}")
        return Problem("ERROR", "PROPERTY_INVENTORY_MISMATCH", EXIT_FAILURE,
                       "cover の一覧が合いません（" + "。".join(parts) + "）")
    absent = [label for label in labels if label not in found]
    if absent:
        return Problem("ERROR", "PROPERTY_INVENTORY_MISMATCH", EXIT_FAILURE,
                       f"計画の対象 {', '.join(absent)} が検証器の結果にありません")
    return None
