"""Optional RTL induction after independent certificate validation (PR-01, route B)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import backends, predicate, procs
from .errors import EXIT_FAILURE, EXIT_UNDECIDED
from .invariant import Certificate
from .jsonutil import JsonError, dump_document, load_json_strict, sha256_hex
from .plan import Plan
from .report import write_file

FILES = ("dut.sv", "invocation.json", "stdout.txt", "stderr.txt", "native/induction.json")
CHECKS = ("initiation", "closure", "exclusion")
SCOPE = ("。さらに同じ RTL を独自版で展開し、指定の仮定の下で不変条件の初期成立、遷移での保存、"
         "目標の排除を確認しました（経路 B）。独自版の展開と Z3 の判定を信頼しています")


def _status(checks: Any, signals: dict[str, Any]) -> tuple[str, int]:
    if not isinstance(checks, dict) or checks.keys() != set(CHECKS):
        raise ValueError("検査の3項目が揃っていません")
    sat = pending = False
    for name, check in checks.items():
        if check == {"status": "UNSAT"}:
            continue
        if isinstance(check, dict) and check.keys() == {"status", "reason"} and check["status"] == "INCONCLUSIVE":
            if check["reason"] in ("query_timeout", "total_timeout", "unknown"):
                pending = True
                continue
        if isinstance(check, dict) and check.keys() == {"status", "frames"} and check["status"] == "SAT":
            frames = check["frames"]
            # UNR selects same-sample covers. Only closure needs two instants.
            if (isinstance(frames, list) and len(frames) == (2 if name == "closure" else 1)
                    and all(isinstance(f, dict) and f.keys() == signals.keys()
                            and all(type(v) is int and v in (0, 1) for v in f.values()) for f in frames)):
                sat = True
                continue
        raise ValueError(f"checks.{name} が不正です")
    if sat:
        return "CANDIDATE_REJECTED", 1
    return ("INCONCLUSIVE", 4) if pending else ("ALL_UNSAT", 0)


def _check(report: Any, rc: int, plan: Plan, label: str, expression: str | None) -> None:
    if (not isinstance(report, dict) or report.get("schema") != "kirimasim-formal/induction/1"
            or report.get("backend") != "native" or report.get("top") != plan.formal_top
            or report.get("target") != {"kind": "cover", "id": label}):
        raise ValueError("形式、検証器、トップまたは対象の cover が違います")
    assumptions = report.get("assumptions")
    if (not isinstance(assumptions, list) or not all(isinstance(a, str) for a in assumptions)
            or sorted(assumptions) != sorted(plan.assumptions)):
        raise ValueError("仮定が計画と違います")
    if error := backends.check_details(report, 3000, None):
        raise ValueError(error)
    signals = report.get("signals")
    if error := backends.check_signals(signals):
        raise ValueError(error)
    if any("kind" not in s or s["width"] != 1 for s in signals.values()):
        raise ValueError("帰納的検査には種別のある1ビットの信号表が必要です")
    if not backends.inputs_match(signals, plan.clock, {i.name: i.width for i in plan.inputs}):
        raise ValueError("信号表の入力が計画と違います")
    states = {n for n, s in signals.items() if s["kind"] == "state"}
    actual = report.get("invariant")
    if expression is not None:
        if actual != predicate.normalize(expression, states):
            raise ValueError("検査した不変条件が計画と違います")
    else:
        predicate.normalize(actual, states)
    if (report.get("status"), rc) != _status(report.get("checks"), signals):
        raise ValueError("3項目の結果、全体の判定、終了値が対応しません")


def confirm(outcome: dict[str, Any], out: Path, key: str, plan: Plan, point_id: str, label: str,
            source: bytes, native: Path, expected_hash: str, certificate: Certificate | None) -> None:
    """Require route B as well. Even an ALL_UNSAT can never upgrade a verdict."""
    assert plan.proof is not None and outcome["verdict"] == "UNREACHABLE"
    expression = plan.proof.invariants.get(point_id)
    origin = "plan" if expression is not None else "negated_cover"
    if expression is None and plan.proof.import_invariants:
        origin = "certificate"
        try:
            expression = predicate.from_certificate(certificate)
        except ValueError as error:
            outcome.update(verdict="INCONCLUSIVE", reason="INVARIANT_UNAVAILABLE", exit_code=EXIT_UNDECIDED,
                           message=f"帰納的検査の候補を取り込めません（{error}）",
                           induction={"origin": origin, "target": label, "status": "NOT_RUN"})
            return
    base = f"evidence/{key}/induction/"
    directory = out / base
    directory.mkdir(parents=True)
    dut = directory / "dut.sv"
    write_file(dut, source)
    args = ["--induct", label]
    if expression is not None:
        args += ["--invariant", expression]
    args += [plan.formal_top, "dut.sv", "native"]
    execution = procs.run([str(native), *args], directory, plan.proof.timeout_s,
                          directory / "stdout.txt", directory / "stderr.txt", [backends.NATIVE.command, *args])
    unsafe = backends.remove_unsafe(directory)
    invocation = dict(execution.record(), sha256=expected_hash, dut_sha256=sha256_hex(source))
    write_file(directory / "invocation.json", dump_document(invocation))
    outcome["evidence"].append(base)
    record = outcome["induction"] = {"origin": origin, "evidence": base, "target": label,
                                     "requested_invariant": expression,
                                     "execution": invocation}

    def failed(reason: str, message: str, verdict: str = "INCONCLUSIVE") -> None:
        outcome.update(verdict=verdict, reason=reason, message=message,
                       exit_code=EXIT_FAILURE if verdict == "ERROR" else EXIT_UNDECIDED)

    path = directory / "native" / "induction.json"
    rc = execution.returncode
    if unsafe or not dut.is_file() or dut.read_bytes() != source or sha256_hex(native.read_bytes()) != expected_hash:
        failed("INDUCTION_EVIDENCE_INVALID", "帰納的検査の入力、検証器または出力先が変わりました", "ERROR")
    elif execution.timed_out:
        failed("INDUCTION_TIMEOUT", "帰納的検査を proof.timeout_s で打ち切りました")
    elif rc == 2 and not path.exists():
        failed("INDUCTION_UNSUPPORTED", "独自版が帰納的検査の入力を受け付けませんでした。stderr.txt を見てください",
               "UNSUPPORTED")
    elif rc not in (0, 1, 4):
        failed("INDUCTION_FAILED", f"帰納的検査が終了値 {rc} で終わりました", "ERROR")
    else:
        try:
            report = load_json_strict(path.read_bytes())
            _check(report, rc, plan, label, expression)
        except (OSError, JsonError, ValueError) as error:
            failed("INDUCTION_REPORT_INVALID", f"induction.json を使えません（{error}）", "ERROR")
            return
        record.update({k: report[k] for k in ("status", "invariant", "checks", "budget", "versions")})
        if rc == 1:
            failed("INVARIANT_REJECTED", "不変条件の候補が成立しません。SAT の状態は初期状態から到達できるとは限りません")
        elif rc == 4:
            failed("INDUCTION_INCONCLUSIVE", "帰納的検査に未決着の項目があります")
        else:
            outcome["message"] += "。独自版の帰納的検査でも3項目すべてが UNSAT でした"
