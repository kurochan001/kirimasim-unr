"""Running the kirimasim-formal fork's bounded CLI and checking its report (spec BMC-01).

The CLI takes ``TOP DEPTH SOURCE.sv NEW_DIR`` and writes ``report.json`` in
the common format ``kirimasim-formal/1`` of kirimasim-formal-tests. UNR
checks the header, the exit code, the assumptions and the property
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

BACKEND = "informal"
REPORT_SCHEMA = "kirimasim-formal/1"
# The fork's fixed internal budget (spec BMC-01, constraints table). The
# plan's timeout_s only stops the run from outside; it cannot extend these.
INTERNAL_BUDGET = {"per_property_s": 3, "prove_total_s": 25}
LABEL = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

STATUS_EXIT = {"BOUNDED_SAFE": 0, "COVERED": 0, "FAILED": 1, "INCONSISTENT": 2, "INCONCLUSIVE": 4}
PROPERTY_STATUS = {
    "cover": ("COVERED", "INCONCLUSIVE"),
    "assert": ("FAILED", "BOUNDED_SAFE", "INCONCLUSIVE"),
}


@dataclass(frozen=True)
class Problem:
    """A run-level outcome that decides every point of the run."""

    verdict: str
    reason: str
    exit_code: int
    message: str


@dataclass
class BackendRun:
    backend: str
    directory: Path  # The fork's NEW_DIR.
    execution: procs.Execution | None = None
    report: dict[str, Any] | None = None
    status: str | None = None
    properties: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    problem: Problem | None = None

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "status": self.status,
            "exit_code": self.execution.returncode if self.execution else None,
            "timed_out": self.execution.timed_out if self.execution else False,
            "internal_budget": dict(INTERNAL_BUDGET),
        }
        if self.problem:
            out["problem"] = {"verdict": self.problem.verdict, "reason": self.problem.reason,
                              "message": self.problem.message}
        return out


def run(executable: Path, top: str, depth: int, source: Path, evidence: Path,
        timeout_s: int) -> BackendRun:
    """Run the fork into ``evidence/informal`` and check what it wrote."""
    directory = evidence / BACKEND
    argv = [str(executable), top, str(depth), str(source), str(directory)]
    display = ["kirimasim-formal", top, str(depth), "<formal.source>", BACKEND]
    backend = BackendRun(BACKEND, directory)
    backend.execution = procs.run(argv, evidence, timeout_s, evidence / "stdout.txt",
                                  evidence / "stderr.txt", display)
    backend.problem = _check(backend, top, depth)
    unsafe = _remove_unsafe(directory)
    if unsafe:
        backend.problem = Problem(
            "ERROR", "EVIDENCE_UNSAFE", EXIT_FAILURE,
            f"検証器の出力先に通常のファイルでないもの（{', '.join(unsafe)}）がありました。"
            "出力先の外を指すおそれがあるので消し、この実行の結果を使いません")
    return backend


def _remove_unsafe(directory: Path) -> list[str]:
    """Delete links and special files under the fork's directory; return their paths.

    The evidence is published as plain files: a link could point a reader
    outside the output, so none is kept or followed.
    """
    found = []
    if not directory.is_dir() or directory.is_symlink():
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
            # Input errors and unsupported designs end with 2 and no report.
            return Problem("UNSUPPORTED", "BACKEND_REJECTED_INPUT", EXIT_UNDECIDED,
                           "検証器が入力を受け付けませんでした（終了値2、report.json なし）。"
                           "未対応の構文や未解決のモジュールがないか stderr.txt と informal/stderr.log を見てください")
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
        return Problem("INCONSISTENT", "LEGAL_PATHS_END", EXIT_INPUT,
                       f"仮定を満たす経路がサンプル {report['assumption_depth_raw']} の後で途切れます"
                       "（assumption_depth_raw）。仮定を点検してください。それより前の到達例は証拠に残します")
    return None


def _check_report(run: BackendRun, report: Any, top: str, depth: int, rc: int) -> str | None:
    """The header, exit code and properties of ``kirimasim-formal/1``; None when sound."""
    if not isinstance(report, dict):
        return "report.json がオブジェクトではありません"
    required = ("schema", "backend", "top", "depth", "status", "assumptions",
                "assumption_depth_raw", "properties")
    missing = [k for k in required if k not in report]
    if missing:
        return f"report.json に {', '.join(missing)} がありません"
    if report["schema"] != REPORT_SCHEMA:
        return f"schema が {report['schema']!r} です（{REPORT_SCHEMA} だけを受理します）"
    if report["backend"] != BACKEND:
        return f"backend が {report['backend']!r} です"
    if report["top"] != top:
        return f"top が {report['top']!r} で、計画の {top!r} と違います"
    if type(report["depth"]) is not int or report["depth"] != depth:
        return f"depth が {report['depth']!r} で、計画の {depth} と違います"
    status = report["status"]
    if status not in STATUS_EXIT:
        return f"status {status!r} は知らない値です"
    if STATUS_EXIT[status] != rc:
        return f"status {status} と終了値 {rc} が対応しません"
    raw = report["assumption_depth_raw"]
    if type(raw) is not int or not 0 <= raw <= depth - 1:
        return f"assumption_depth_raw {raw!r} が 0〜{depth - 1} の整数ではありません"
    if (status == "INCONSISTENT") != (raw < depth - 1):
        return f"status {status} と assumption_depth_raw {raw} が対応しません"
    assumptions = report["assumptions"]
    if not isinstance(assumptions, list) or any(
            type(a) is not str or not LABEL.fullmatch(a) for a in assumptions):
        return "assumptions がラベルの配列ではありません"
    if len(set(assumptions)) != len(assumptions):
        return "assumptions に重複があります"
    properties = report["properties"]
    if not isinstance(properties, list) or not properties:
        return "properties が空か、配列ではありません。空の結果を成功とは扱いません"
    for i, prop in enumerate(properties):
        where = f"properties[{i}]"
        if not isinstance(prop, dict):
            return f"{where} がオブジェクトではありません"
        kind, pid, pstatus = prop.get("kind"), prop.get("id"), prop.get("status")
        if kind not in PROPERTY_STATUS:
            return f"{where}.kind {kind!r} は知らない値です"
        if type(pid) is not str or not LABEL.fullmatch(pid):
            return f"{where}.id {pid!r} が単純なラベルではありません"
        if (kind, pid) in run.properties or pid in assumptions:
            return f"ラベル {pid} が重複しています"
        if pstatus not in PROPERTY_STATUS[kind]:
            return f"{where}（{pid}）の status {pstatus!r} は {kind} の値ではありません"
        witness = pstatus in ("COVERED", "FAILED")
        extra = set(prop) - {"kind", "id", "status"} - ({"sample", "vcd"} if witness else set())
        if extra:
            return f"{where}（{pid}）に知らない欄 {', '.join(sorted(extra))} があります"
        if witness:
            sample = prop.get("sample")
            if type(sample) is not int or not 0 <= sample < depth:
                return f"{where}（{pid}）の sample {sample!r} が 0〜{depth - 1} の範囲にありません"
            if prop.get("vcd") != f"work/{top}.{pid}.vcd":
                return f"{where}（{pid}）の vcd {prop.get('vcd')!r} が work/{top}.{pid}.vcd ではありません"
        run.properties[(kind, pid)] = prop
    kinds = {k for k, _ in run.properties}
    statuses = {p["status"] for p in run.properties.values()}
    expected = ("INCONSISTENT" if status == "INCONSISTENT" else
                "FAILED" if "FAILED" in statuses else
                "INCONCLUSIVE" if "INCONCLUSIVE" in statuses else
                "BOUNDED_SAFE" if "assert" in kinds else "COVERED")
    if status != expected:
        return f"全体の status {status} が各プロパティの結果（{expected} になるはず）と合いません"
    run.status = status
    return None


def check_inventory(run: BackendRun, assumptions: tuple[str, ...], covers: set[str],
                    labels: list[str]) -> Problem | None:
    """Compare the report with the plan and the simulation's list of covers.

    ``covers`` are the labels of every cover directly in the DUT instance in
    the coverage file, selected or not; ``labels`` are the planned targets.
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
