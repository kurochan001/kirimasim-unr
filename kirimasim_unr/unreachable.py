"""U2b: deciding UNREACHABLE from the proof runs, and the review candidates (spec PR-01, PR-02).

The searches of U1 decide each point first. The proof then adds what the
upstream shell proved, but only through a certificate that the independent
tools confirmed (route A). The rules, in order:

1. A proof against a witness (a replayed one, or a checker's COVERED
   status) or against a simulation hit is a DISAGREEMENT.
2. A confirmed proof decides a point that U1 left undecided (exit 4).
   Points that U1 answered with an error or a contradiction keep that answer.
   When neither decides, the worse exit code wins; between two undecided
   answers the proof's is shown (U1's goes to ``search``), unless a checker
   found a witness that the replay could not confirm.
3. With assumptions, every required cover (``formal.required``) must be
   covered in the same run with a confirmed trace. One proven unreachable
   makes every proof of the run INCONSISTENT / OVERCONSTRAINED; one not
   confirmed leaves them INCONCLUSIVE.
4. The run without the environment assumptions is recorded next to each
   proof: a cover that the shell covers there depends on them.

A proven point becomes a review candidate only from a run without errors,
contradictions or mapping errors, after the baseline rerun, and when the
parameters are known to be the DUT's own (no ``parameter`` in the DUT, or the
plan declares that the simulation instance overrides none).
"""

from __future__ import annotations

import re
from typing import Any

from .certificates import TIMEOUT, VALID
from .coverage import HIT, PointResult
from .errors import EXIT_FAILURE, EXIT_INPUT, EXIT_OK, EXIT_UNDECIDED
from .jsonutil import sha256_hex
from .proof import NONE, ProofRun

ROUTE = "certificate"
CHECKED_SCOPE = (
    "上流シェル（InFormal）の証明書を、InFormal とコードを共有しない Certifaiger・AIGER ツール・Kissat で"
    "確認しました。確認の対象は InFormal が作ったビットレベルのモデルで、SystemVerilog の展開、Btor2 への変換、"
    "ビット展開は InFormal を信頼しています（仕様 PR-01 の経路 A）"
)
PARAMETER = re.compile(r"\bparameter\b")
BLOCKING = ("ERROR", "DISAGREEMENT", "INCONSISTENT", "MAPPING_ERROR")
EXIT_ORDER = (EXIT_FAILURE, EXIT_INPUT, EXIT_UNDECIDED, EXIT_OK)


def _outcome(verdict: str, reason: str, exit_code: int, message: str, **rest: Any) -> dict[str, Any]:
    return {"verdict": verdict, "reason": reason, "exit_code": exit_code, "message": message, **rest}


def answer(run: ProofRun, label: str) -> dict[str, Any]:
    """What the proof run says about one cover, as an outcome with a ``proven`` flag."""
    if run.problem is not None:
        p = run.problem
        return _outcome(p.verdict, p.reason, p.exit_code, p.message, proven=False)
    prop = run.properties[label]
    if prop.status == "unreachable":
        if prop.check == VALID:
            return _outcome("UNREACHABLE", "CERTIFICATE_CHECKED", EXIT_OK,
                            f"上流シェルの {prop.engine or '証明エンジン'} が到達不能と答え、その証明書"
                            f"（{prop.evidence_kind}）を独立の検査器で確認しました", proven=True)
        if prop.check == TIMEOUT:
            return _outcome("INCONCLUSIVE", "CERTIFICATE_CHECK_TIMEOUT", EXIT_UNDECIDED,
                            f"証明書の検査が proof.timeout_s の間に終わりませんでした（{prop.detail}）", proven=False)
        assert prop.check == NONE
        return _outcome("INCONCLUSIVE", "NO_CERTIFICATE", EXIT_UNDECIDED,
                        f"上流シェルは到達不能と答えましたが、検査できる証明書がありません（{prop.detail}）。"
                        "生の答えは調査用の情報として残します", proven=False)
    if prop.status == "covered":
        return _outcome("INCONCLUSIVE", "SHELL_COVERED", EXIT_UNDECIDED,
                        f"上流シェルは到達すると答えました（深さ {prop.depth}）。到達不能の証明はありません", proven=False)
    return _outcome("INCONCLUSIVE", "NOT_PROVEN", EXIT_UNDECIDED,
                    f"上流シェルは決着しませんでした（{prop.status}）", proven=False)


def _record(run: ProofRun, relaxed: ProofRun | None, label: str) -> dict[str, Any]:
    record: dict[str, Any] = {"route": ROUTE, "evidence": run.evidence}
    if run.problem is not None:
        record["problem"] = run.problem.reason
    prop = run.properties.get(label)
    if prop is not None:
        record.update(prop.record())
    if relaxed is not None:
        other = relaxed.properties.get(label)
        record["without_environment"] = {
            "evidence": relaxed.evidence,
            "disabled_assumptions": list(relaxed.disabled),
            "status": other.status if other and relaxed.problem is None else None,
            **({"problem": relaxed.problem.reason} if relaxed.problem else {}),
            "note": "証明書を検査していない参考の結果です",
        }
    return record


def combine(u1: dict[str, Any], run: ProofRun, relaxed: ProofRun | None, label: str) -> dict[str, Any]:
    """The point's outcome from U1's answer and the proof (rules 1 and 2 of the module)."""
    proof = answer(run, label)
    record = _record(run, relaxed, label)
    evidence = sorted(set(u1.get("evidence", [])) | {run.evidence} | ({relaxed.evidence} if relaxed else set()))
    base = {k: v for k, v in u1.items() if k not in ("verdict", "reason", "exit_code", "message", "evidence")}
    base.update(evidence=evidence, proof=record)
    witness = any(r.get("status") == "COVERED" for r in u1.get("backends", {}).values())
    if proof["proven"]:
        if u1["verdict"] == "REACHABLE" or witness:
            return _outcome("DISAGREEMENT", "PROOF_AGAINST_WITNESS", EXIT_FAILURE,
                            "検証器の到達例があるのに、上流シェルの証明書は到達不能を示しました。"
                            "どちらかのモデルが違います。証拠を残して調べてください", **base)
        if u1["exit_code"] == EXIT_UNDECIDED:
            return _outcome(proof["verdict"], proof["reason"], proof["exit_code"], proof["message"],
                            search={"verdict": u1["verdict"], "reason": u1["reason"]}, **base)
        return dict(u1, **base, message=u1.get("message", "") + "（証明は採用しません）")
    if u1["verdict"] == "REACHABLE":
        result = dict(u1, **base)
        if proof["exit_code"] in (EXIT_FAILURE, EXIT_INPUT):
            result["notices"] = list(u1.get("notices", [])) + [
                {"backend": "proof", "verdict": proof["verdict"], "reason": proof["reason"]}]
            result["exit_code"] = _worst([u1["exit_code"], proof["exit_code"]])
        return result
    if _rank(proof["exit_code"]) < _rank(u1["exit_code"]) or (
            proof["exit_code"] == u1["exit_code"] == EXIT_UNDECIDED and not witness):
        return _outcome(proof["verdict"], proof["reason"], proof["exit_code"], proof["message"],
                        search={"verdict": u1["verdict"], "reason": u1["reason"]}, **base)
    return dict(u1, **base)


def _rank(code: int) -> int:
    return EXIT_ORDER.index(code)


def _worst(codes: list[int]) -> int:
    return min(codes, key=_rank)


def required_state(run: ProofRun, labels: tuple[str, ...]) -> dict[str, str]:
    """REACHABLE (covered, trace confirmed), UNREACHABLE (shell says so) or NOT_CONFIRMED per cover."""
    states = {}
    for label in labels:
        prop = run.properties.get(label)
        if run.problem is not None or prop is None:
            states[label] = "NOT_CONFIRMED"
        elif prop.status == "unreachable":
            states[label] = "UNREACHABLE"
        elif prop.status == "covered" and prop.check == VALID:
            states[label] = "REACHABLE"
        else:
            states[label] = "NOT_CONFIRMED"
    return states


def apply_required(outcomes: dict[str, dict[str, Any]], states: dict[str, str], assumptions: tuple[str, ...]) -> None:
    """Rule 3: the required covers under the assumptions."""
    if not assumptions:
        return
    lost = sorted(label for label, s in states.items() if s == "UNREACHABLE")
    open_ = sorted(label for label, s in states.items() if s == "NOT_CONFIRMED")
    for outcome in outcomes.values():
        if outcome["verdict"] != "UNREACHABLE":
            continue
        if lost:
            outcome.update(verdict="INCONSISTENT", reason="OVERCONSTRAINED", exit_code=EXIT_INPUT,
                           message=f"仮定の下で必須の動作 {', '.join(lost)} に到達できません。仮定が強すぎます。"
                                   "この仮定に頼る証明は採用しません")
        elif open_:
            outcome.update(verdict="INCONCLUSIVE", reason="REQUIRED_NOT_CONFIRMED", exit_code=EXIT_UNDECIDED,
                           message=f"必須の動作 {', '.join(open_)} に仮定の下で到達できることを確かめられませんでした。"
                                   "仮定が強すぎないと言えないので、証明は採用しません")


def apply_hits(outcomes: dict[str, dict[str, Any]], points: list[PointResult], run: ProofRun) -> None:
    """Rule 1 for the points the simulation hit: the shell must not call them unreachable."""
    if run.problem is not None:
        return
    for point in points:
        prop = run.properties.get(point.target.label)
        if point.scan != HIT or prop is None or prop.status != "unreachable":
            continue
        outcome = outcomes[point.target.id]
        outcome.update(verdict="DISAGREEMENT", reason="PROOF_AGAINST_SIMULATION", exit_code=EXIT_FAILURE,
                       message="シミュレーションで到達した点を、上流シェルは到達不能と答えました。"
                               "シミュレーションは DUT の仮定を検査して通っているので、どちらかのモデルが違います",
                       proof=_record(run, None, point.target.label))
        outcome["evidence"] = sorted(set(outcome.get("evidence", [])) | {run.evidence})


def scope(assumptions: tuple[str, ...], roles: dict[str, str]) -> dict[str, Any]:
    environment = [a for a in assumptions if roles.get(a) == "environment"]
    if environment:
        kind, text = "environment", "指定した環境の下で到達不能（環境の仮定に頼る条件付きの結果）"
    elif assumptions:
        kind, text = "reset", "初期化（リセット）の仮定だけの下で到達不能"
    else:
        kind, text = "none", "仮定なしで到達不能"
    return {"kind": kind, "text": text, "assumptions": [{"label": a, "role": roles.get(a)} for a in assumptions]}


def withhold(outcomes: dict[str, dict[str, Any]], rerun: bool, dut_text: str,
             overrides: dict[str, int] | None, required_ids: set[str]) -> None:
    """Mark each UNREACHABLE point with ``candidate`` and the missing checks (spec PR-02, P07, P13)."""
    blocking = sorted({o["verdict"] for o in outcomes.values()} & set(BLOCKING))
    for point_id, outcome in outcomes.items():
        if outcome["verdict"] != "UNREACHABLE":
            continue
        reasons = []
        if point_id in required_ids:
            reasons.append({"code": "REQUIRED_BEHAVIOUR",
                            "message": "計画が必須の動作（formal.required）とした cover です。除外せず、"
                                       "RTL の不具合の候補として調べてください"})
        if blocking:
            reasons.append({"code": "RUN_HAS_PROBLEMS",
                            "message": f"同じ実行に {', '.join(blocking)} の点があります"})
        if not rerun:
            reasons.append({"code": "BASELINE_NOT_RERUN",
                            "message": "--rerun-baseline で元の実行を再現していません（IN-02.5）"})
        if PARAMETER.search(dut_text) and overrides is None:
            reasons.append({"code": "PARAMETERS_UNCONFIRMED",
                            "message": "DUT に parameter があり、シミュレーションのインスタンスが上書きしていないことを"
                                       "確かめられません。計画の formal.parameter_overrides に {} と申告してください"})
        outcome["candidate"] = not reasons
        if reasons:
            outcome["withheld"] = reasons


def candidates(outcomes: dict[str, dict[str, Any]], rows: list[dict[str, Any]], out_path: Any,
               scope_record: dict[str, Any], overrides: dict[str, int] | None) -> list[dict[str, Any]]:
    """The review candidates in plan order (spec PR-02)."""
    result = []
    for row in rows:
        outcome = outcomes[row["id"]]
        if outcome["verdict"] != "UNREACHABLE" or not outcome.get("candidate"):
            continue
        proof = outcome["proof"]
        base = proof["evidence"]
        names = ["prove.tcl", "stdout.txt", "probe.json"] + ([proof["summary"]] if "summary" in proof else []) \
            + list(proof.get("files", [])) + ([proof["check_dir"] + "check.json"] if "check_dir" in proof else [])
        evidence = [{"path": base + name, "sha256": sha256_hex((out_path / (base + name)).read_bytes())}
                    for name in names]
        result.append({
            "id": row["id"],
            "kind": row["kind"],
            "name": row["name"],
            "point_key": row["point_key"],
            "model_key": row["model_key"],
            "run_key": row["run_key"],
            "verdict": "UNREACHABLE",
            "route": ROUTE,
            "checked_scope": CHECKED_SCOPE,
            "scope": scope_record,
            "helpers": [],
            "parameters": {"overrides": overrides, "source": "plan" if overrides is not None else "none_in_dut"},
            "engine": proof.get("engine"),
            "evidence_kind": proof.get("evidence_kind"),
            "without_environment": proof.get("without_environment"),
            "evidence": evidence,
            "manifest": "manifest.json",
            "exclude_draft": {
                "kind": row["kind"],
                "point": row["name"],
                "reason_class": None,
                "evidence": base,
                "note": "理由の分類、承認者、日時は人がレビューで書きます。manifest.json のハッシュも写してください",
            },
            "review": "PENDING",
        })
    return result
