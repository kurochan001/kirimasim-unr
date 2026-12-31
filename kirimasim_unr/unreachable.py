"""U2b: deciding UNREACHABLE from the proof runs, and the review candidates (spec PR-01, PR-02).

The searches of U1 decide each point first. The proof then adds what the
upstream shell proved, but only through a certificate that the independent
tools confirmed (route A). The rules, in order:

1. A proof against a witness (a replayed one, or a checker's COVERED
   status) or against a simulation hit is a DISAGREEMENT. Every cover of
   the instance that the simulation hit counts, selected or not: a hit
   cover outside the plan makes the run's other answers notices of the
   disagreement.
2. A confirmed proof decides a point that U1 left undecided (exit 4).
   Points that U1 answered with an error or a contradiction keep that answer.
   When neither decides, the worse exit code wins; between two undecided
   answers the proof's is shown (U1's goes to ``search``), unless a checker
   found a witness that the replay could not confirm.
3. With assumptions, every required cover (``formal.required``) and every
   cover the simulation hit must be covered in the same run with a
   confirmed trace. A required cover proven unreachable makes every proof of
   the run INCONSISTENT / OVERCONSTRAINED; one not confirmed leaves them
   INCONCLUSIVE.
4. The run without the environment assumptions is recorded next to each
   proof: a cover that the shell covers there depends on them.

A proven point becomes a review candidate only from a run without errors,
contradictions or mapping errors (on any point, notices included), after the
baseline rerun, when the parameters are known to be the DUT's own (no
parameter in the DUT, or the plan declares that the simulation instance
overrides none), and when nothing shows that the two-valued proof may miss
the four-valued simulation (spec PR-02): no free input in the point's model
that is not a DUT port (an X or Z literal, an undriven signal), no state
without an initial value unless an assumption has the role reset, no
replay of another point that found a four-valued difference, and nothing in
the elaborated DUT that the simulator evaluates differently (modelgap).
"""

from __future__ import annotations

import re
from typing import Any

from . import induction, modelgap, review
from .certificates import TIMEOUT, VALID
from .coverage import PointResult
from .errors import EXIT_FAILURE, EXIT_INPUT, EXIT_OK, EXIT_UNDECIDED
from .jsonutil import sha256_hex
from .proof import NONE, ProofRun
from .simcheck import NOT_RUN, UNDETERMINED, VIOLATED, X_AFTER_RESET

ROUTE = "certificate"
CHECKED_SCOPE = (
    "上流シェル（InFormal）の証明書を、InFormal とコードを共有しない Certifaiger・AIGER ツール・Kissat で"
    "確認しました。確認の対象は InFormal が作ったビットレベルのモデルで、SystemVerilog の展開、Btor2 への変換、"
    "ビット展開は InFormal を信頼しています（仕様 PR-01 の経路 A）。その信頼は、シミュレーションがたどった状態に"
    "不変条件を照らす検査（simulation_check）でだけ、試験が通った状態について確かめています"
)
FSM_SCOPE = (
    "。生成器が抽出した初期値と次状態の式を元の DUT から再生成し、初回と値が変わったときだけ数える"
    "本体の状態・遷移の回数と照合しました。各目標が連続する立ち上がりでの実際のレジスタの変化と"
    "一致することを、監視の到達不能の証明書で確かめました。X・Z や other は証明の対象外です"
)
EXPRESSION_SCOPE = (
    "。2項の論理式について、4値の真理値表で全11点の回数を実測と照合し、2値の目標と"
    "真理値表の不一致が到達不能であることを独立に検査しました。左右の項と演算子の抽出、"
    "各立ち上がりでの評価は生成器を信頼しています。X・Z の動作は証明に含みません"
)
# U3c: what a code point's candidate adds to the scope.
CODE_SCOPE = (
    "。行・分岐の点の目標は対応表の生成器が作った条件で、UNR は SystemVerilog の式を評価していません。"
    "目標と測定点の対応（位置・番号・向き）と、試験の実行での回数を確かめ、目標の構造（分岐文の向きが文の実行を"
    "網羅して排他であること、文の条件がそれを囲む向きの条件と等しいこと、根の文の条件が 1'b1 であること）を、"
    "構造の監視を到達不能とした証明書で確かめました。向きの条件そのもの（RTL の if の条件や case の項目を書き換えた"
    "もの）と、根の文がクロックの立ち上がりごとに実行されることは生成器を信頼しており、試験の実行の回数でだけ"
    "確かめています。X・Z の値でだけ通る向き（すべての値を項目に書いた case の default など）は、2値の証明の"
    "対象外です（PR-02）"
)
# U4a: what a toggle point's candidate adds to the scope.
TOGGLE_SCOPE = (
    "。トグルの点の目標は対応表の生成器が作った条件で、UNR は SystemVerilog の式を評価していません。"
    "目標と測定点の対応（宣言の位置・番号・向き）と、試験の実行での回数を確かめ、目標がそのビット（パックした値の"
    "最下位ビットからの位置）の実際の変化と一致することを、トグルの監視を到達不能とした証明書で確かめました。"
    "その信号が立ち上がりの時刻スロットでだけ変わることは、DUT の文字列の保守的な検査（モジュールの直下の宣言で、"
    "always_ff @(posedge) の nonblocking 代入だけで書き換える）で確かめています"
)
# The keyword, or a parameter port list or override without it (`module m #(int W = 1)`).
# Comments count too: a false alarm only asks for the declaration.
PARAMETER = re.compile(r"\bparameter\b|#\s*\(")
# Where analyze keeps the two kirimasim inspect queries (kirimasim_unr.design).
INSPECT_EVIDENCE = "evidence/inspect/"
SHOWN_GAPS = 3  # Findings of modelgap in one message; the report has them all.
BLOCKING = ("ERROR", "DISAGREEMENT", "INCONSISTENT", "MAPPING_ERROR")
FOUR_STATE = ("FOUR_STATE_DIFFERENCE", "WITNESS_NEEDS_INITIAL_STATE")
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


def _relaxed(run: ProofRun, label: str) -> dict[str, Any]:
    other = run.properties.get(label)
    return {
        "evidence": run.evidence,
        "disabled_assumptions": list(run.disabled),
        "status": other.status if other and run.problem is None else None,
        **({"problem": run.problem.reason} if run.problem else {}),
    }


def _record(run: ProofRun, relaxed: ProofRun | None, label: str,
            each: dict[str, ProofRun] | None = None) -> dict[str, Any]:
    record: dict[str, Any] = {"route": ROUTE, "evidence": run.evidence}
    if run.inventory is not None:
        record["inventory"] = run.inventory
    if run.problem is not None:
        record["problem"] = run.problem.reason
    prop = run.properties.get(label)
    if prop is not None:
        record.update(prop.record())
    if relaxed is not None:
        record["without_environment"] = dict(_relaxed(relaxed, label), note="証明書を検査していない参考の結果です")
    if each:
        runs = {assumption: _relaxed(item, label) for assumption, item in each.items()}
        record["without_each"] = {"runs": runs,
                                  "note": "環境の仮定を1つずつ外した、証明書を検査していない参考の結果です"}
        if prop is not None and prop.status == "unreachable" and run.problem is None:
            # Removing one of these alone makes the cover reachable: the proof leans on each of them.
            record["without_each"]["leans_on"] = [a for a, r in runs.items() if r["status"] == "covered"]
            # These runs did not settle the cover (a problem, a time-out, undetermined): unknown, not independent.
            record["without_each"]["undecided"] = [a for a, r in runs.items()
                                                   if r["status"] not in ("covered", "unreachable")]
    return record


def proof_record(run: ProofRun, label: str) -> dict[str, Any]:
    """What the run says about one cover, as a point's ``proof`` record."""
    return _record(run, None, label)


def evidence_paths(record: dict[str, Any]) -> list[str]:
    """The files of a proof record, relative to the output: the run's Tcl, output and report, and the cover's own."""
    base = record["evidence"]
    names = ["prove.tcl", "stdout.txt", "probe.json"] + ([record["summary"]] if "summary" in record else []) \
        + list(record.get("files", [])) + ([record["check_dir"] + "check.json"] if "check_dir" in record else [])
    if record.get("inventory", {}).get("status") == "CHECKED":
        names += ["inventory.btor2", "inventory.svmeta.json", "inventory.stderr.txt"]
    return [base + name for name in names]


def combine(u1: dict[str, Any], run: ProofRun, relaxed: ProofRun | None, label: str,
            each: dict[str, ProofRun] | None = None) -> dict[str, Any]:
    """The point's outcome from U1's answer and the proof (rules 1 and 2 of the module)."""
    proof = answer(run, label)
    record = _record(run, relaxed, label, each)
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


def worst_exit(codes: list[int]) -> int:
    """The most severe exit code (3, 2, 4, 0)."""
    return _worst(codes)


def worse(code: int, than: int) -> bool:
    """Whether exit code ``code`` is more severe than ``than``."""
    return _rank(code) < _rank(than)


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


def apply_required(outcomes: dict[str, dict[str, Any]], states: dict[str, str], assumptions: tuple[str, ...],
                   hits: set[str]) -> None:
    """Rule 3: the required covers and the simulation's hits under the assumptions.

    A hit that the shell calls unreachable is not an overconstraint: the
    simulation obeyed the same assumptions, so ``apply_hits`` makes it a
    disagreement.
    """
    if not assumptions:
        return
    lost = sorted(label for label, s in states.items() if s == "UNREACHABLE" and label not in hits)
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
                           message=f"必須の動作かシミュレーションで到達した cover（{', '.join(open_)}）に、"
                                   "仮定の下で到達できることを確かめられませんでした。"
                                   "仮定が強すぎないと言えないので、証明は採用しません")


def apply_hits(outcomes: dict[str, dict[str, Any]], points: list[PointResult], hits: set[str],
               run: ProofRun, code: dict[str, PointResult] | None = None) -> list[dict[str, Any]]:
    """Rule 1 for every cover the simulation hit: the shell must not call it unreachable.

    ``hits`` are the labels of the instance's covers with successes, selected
    or not, and of the generated targets of hit code points (U3c). A selected
    one becomes a DISAGREEMENT; one outside the plan is a finding and a
    notice on every selected point, since the same model proved them.
    ``code`` maps the labels of generated targets to their code points.
    Returns the findings.
    """
    if run.problem is not None:
        return []
    message = ("シミュレーションで到達した cover を、上流シェルは到達不能と答えました。"
               "シミュレーションは DUT の仮定を検査して通っているので、どちらかのモデルが違います")
    # Code points (U3) have no label: they come by their generated targets' labels.
    targets = {p.target.label: p for p in points if p.target.label is not None} | dict(code or {})
    findings = []
    for label in sorted(hits):
        prop = run.properties.get(label)
        if prop is None or prop.status != "unreachable":
            continue
        point = targets.get(label)
        # A selected cover is in hits when the plan's run hit it; a code point's target also when
        # another run of code_target_runs hit its point (U3c).
        if point is not None:
            outcome = outcomes[point.target.id]
            outcome.update(verdict="DISAGREEMENT", reason="PROOF_AGAINST_SIMULATION", exit_code=EXIT_FAILURE,
                           message=message.replace("cover", "点", 1), proof=_record(run, None, label))
            outcome["evidence"] = sorted(set(outcome.get("evidence", [])) | {run.evidence})
            continue
        findings.append({"kind": "disagreement", "id": label, "reason": "PROOF_AGAINST_SIMULATION",
                         "evidence": run.evidence, "message": message + "（計画の対象外の cover）"})
    if findings:
        labels = [f["id"] for f in findings]
        for point in targets.values():
            outcome = outcomes[point.target.id]
            if outcome["verdict"] == "DISAGREEMENT":
                continue
            outcome["notices"] = list(outcome.get("notices", [])) + [
                {"backend": "proof", "verdict": "DISAGREEMENT", "reason": "PROOF_AGAINST_SIMULATION",
                 "covers": labels}]
            outcome["exit_code"] = EXIT_FAILURE
    return findings


def scope(assumptions: tuple[str, ...], roles: dict[str, str]) -> dict[str, Any]:
    environment = [a for a in assumptions if roles.get(a) == "environment"]
    if environment:
        kind, text = "environment", "指定した環境の下で到達不能（環境の仮定に頼る条件付きの結果）"
    elif assumptions:
        kind, text = "reset", "初期化（リセット）の仮定だけの下で到達不能"
    else:
        kind, text = "none", "仮定なしで到達不能"
    return {"kind": kind, "text": text, "assumptions": [{"label": a, "role": roles.get(a)} for a in assumptions]}


def _problems(outcomes: dict[str, dict[str, Any]]) -> list[str]:
    """Verdicts and notices that keep every candidate of the run back."""
    found = set()
    for outcome in outcomes.values():
        if outcome["verdict"] in BLOCKING:
            found.add(outcome["verdict"])
        if outcome["exit_code"] in (EXIT_FAILURE, EXIT_INPUT):
            found.update(f"{n['verdict']}（{n['reason']}）" for n in outcome.get("notices", []))
    return sorted(found)


def _four_state(outcomes: dict[str, dict[str, Any]]) -> list[str]:
    """Points whose replay found the four-valued simulation away from the two-valued witness."""
    found = []
    for point_id, outcome in outcomes.items():
        reasons = {outcome["reason"], *(n["reason"] for n in outcome.get("notices", [])),
                   *(r.get("witness") for r in outcome.get("backends", {}).values())}
        if reasons & set(FOUR_STATE):
            found.append(point_id)
    return sorted(found)


def apply_simulation(outcomes: dict[str, dict[str, Any]], results: dict[str, dict[str, Any]]) -> None:
    """Record the invariant against the simulated states (simcheck) and undo UNREACHABLE where one breaks it."""
    for point_id, result in results.items():
        outcome = outcomes[point_id]
        if isinstance(outcome.get("proof"), dict):
            outcome["proof"]["simulation"] = result
        if result["state"] != VIOLATED or outcome["verdict"] != "UNREACHABLE":
            continue
        frames = [f"{w['wave']} のクロック {', '.join(map(str, w['violations']))}"
                  for w in result["waves"] if w.get("violations")]
        rest = {k: v for k, v in outcome.items() if k not in ("verdict", "reason", "exit_code", "message")}
        outcomes[point_id] = _outcome(
            "DISAGREEMENT", "INVARIANT_AGAINST_SIMULATION", EXIT_FAILURE,
            "検査器が認めた不変条件を、シミュレーションがたどった状態が破りました"
            f"（{'、'.join(frames)}）。InFormal のモデルと kirimasim の DUT の読み方が違うか、"
            "ビットへの名前の当て方が違います。証拠を残して調べてください（仕様 PR-02）", **rest)


def withhold(outcomes: dict[str, dict[str, Any]], rerun: bool, dut_text: str,
             overrides: dict[str, int] | None, required_ids: set[str], run: ProofRun,
             labels: dict[str, str], reset_assumed: bool, parameters_confirmed: bool = False,
             code_gaps: dict[str, str] | None = None, model_gaps: tuple[modelgap.Gap, ...] = ()) -> None:
    """Mark each UNREACHABLE point with ``candidate`` and the missing checks (spec PR-02, P07, P13).

    ``code_gaps``: code points whose generated target may hide a four-valued case (U3c).
    ``model_gaps``: what modelgap found in the elaborated DUT. They hold for every point: which of them
    reach a point is not decided here.

    ``parameters_confirmed``: kirimasim inspect found the simulated instance's parameters equal to
    the DUT's own (requirement K2), so no declaration is needed.
    """
    blocking = _problems(outcomes)
    four_state = _four_state(outcomes)
    for point_id, outcome in outcomes.items():
        if outcome["verdict"] != "UNREACHABLE":
            continue
        reasons = []
        prop = run.properties.get(labels[point_id])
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
        if PARAMETER.search(dut_text) and overrides is None and not parameters_confirmed:
            reasons.append({"code": "PARAMETERS_UNCONFIRMED",
                            "message": "DUT にパラメーター（parameter か #(...)）があり、シミュレーションのインスタンスが"
                                       "上書きしていないことを確かめられません。計画の formal.parameter_overrides に {} と"
                                       "申告してください"})
        free = prop.free_inputs if prop else []
        gaps = []
        if run.inventory is not None and run.inventory["status"] != "CHECKED":
            gaps.append(run.inventory["problem"])
        if free:
            gaps.append(f"モデルに DUT のポートでない自由な入力 {', '.join(free)} があります（X・Z のリテラルや"
                        "未接続の信号を、2値のモデルは任意の値に置き換えます）")
        if four_state:
            gaps.append(f"点 {', '.join(four_state)} の再生で、4値のシミュレーションが2値の到達例と食い違いました")
        if code_gaps and point_id in code_gaps:
            gaps.append(code_gaps[point_id])
        gaps += [gap.message for gap in model_gaps[:SHOWN_GAPS]]
        if len(model_gaps) > SHOWN_GAPS:
            gaps.append(f"ほかに {len(model_gaps) - SHOWN_GAPS} 件あります（report.json の analysis.elaboration.gaps）")
        simulated = (outcome.get("proof") or {}).get("simulation") or {}
        if simulated.get("state") == UNDETERMINED:
            frames = [f"{w['wave']} のクロック {', '.join(map(str, w['undetermined']))}"
                      for w in simulated["waves"] if w.get("undetermined")]
            gaps.append(f"証明した不変条件を、シミュレーションがたどった状態で X・Z のため評価できません"
                        f"（{'、'.join(frames)}）")
        if gaps:
            reasons.append({"code": "FOUR_STATE_GAP",
                            "message": "。".join(gaps) + "。2値の証明が4値の動作を取りこぼすおそれがあります（仕様 PR-02）"})
        uninitialized = prop.open_states() if prop else []
        if uninitialized and not reset_assumed:
            reasons.append({"code": "UNINITIALIZED_STATE",
                            "message": f"初期値のない状態 {', '.join(uninitialized)} があり、reset の役割の仮定が"
                                       "ありません。4値のシミュレーションでは X から始まり、2値の証明が"
                                       "取りこぼす動作があり得ます（仕様 PR-02）"})
        after = (outcome.get("proof") or {}).get("states_after_reset") or {}
        if uninitialized and reset_assumed and after.get("state") == X_AFTER_RESET:
            names = [*(f"{n}（時刻 {after['first_x'][n]}）" if n in after.get("first_x", {}) else n
                       for n in after["x"]),
                     *(f"{n}（波形にない）" for n in after["missing"]),
                     *(f"{n}（InFormal が作った状態で、DUT にない）" for n in after["internal"])]
            reasons.append({"code": "UNINITIALIZED_STATE",
                            "message": f"初期値のない状態 {', '.join(names)} が、基準再実行（{after['wave']}）で"
                                       "リセットが効いた後のクロックでも X・Z か、値が分かりません。リセットが"
                                       "この状態を決めていないので、X の伝搬を2値の証明が取りこぼす動作があり"
                                       "得ます（仕様 PR-02）"})
        elif uninitialized and reset_assumed and after.get("state") in (None, NOT_RUN):
            reasons.append({"code": "UNINITIALIZED_STATE",
                            "message": f"初期値のない状態 {', '.join(uninitialized)} を、リセットが決めることを"
                                       f"基準再実行の波形で確かめられません（{after.get('detail', '検査していません')}。"
                                       "仕様 PR-02）"})
        outcome["candidate"] = not reasons
        if reasons:
            outcome["withheld"] = reasons


def candidates(outcomes: dict[str, dict[str, Any]], rows: list[dict[str, Any]], out_path: Any,
               scope_record: dict[str, Any], overrides: dict[str, int] | None,
               parameters_confirmed: bool = False,
               code: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """The review candidates in plan order (spec PR-02).

    ``code`` gives, for a code point (U3c), the fields to add (its generated
    target, the table, the anchoring, a wider checked scope) and more files
    for the evidence.
    """
    result = []
    for row in rows:
        outcome = outcomes[row["id"]]
        if outcome["verdict"] != "UNREACHABLE" or not outcome.get("candidate"):
            continue
        proof = outcome["proof"]
        base = proof["evidence"]
        extra = (code or {}).get(row["id"], {})
        paths = evidence_paths(proof) + [path for path in extra.get("paths", []) if path not in evidence_paths(proof)]
        paths = list(dict.fromkeys(paths))
        confirmation = outcome.get("induction")
        if confirmation:
            paths += [confirmation["evidence"] + name for name in induction.FILES]
        if parameters_confirmed:
            paths += [f"{INSPECT_EVIDENCE}{name}.json" for name in ("simulation", "dut")]
        paths += [modelgap.EVIDENCE + name for name in modelgap.FILES]
        evidence = [{"path": path, "sha256": sha256_hex((out_path / path).read_bytes())} for path in paths]
        # A code point is more than its instance: its place, ordinal and direction (U3c).
        point = {"source": row["source"]["coverage"], "ordinal": row["ordinal"], "arm": row["arm"]} \
            if "ordinal" in row else {}
        regression = review.code_reference(row)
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
            "parameters": {"overrides": overrides,
                           "source": ("inspect" if parameters_confirmed else
                                      "plan" if overrides is not None else "none_in_dut")},
            "engine": proof.get("engine"),
            "evidence_kind": proof.get("evidence_kind"),
            "without_environment": proof.get("without_environment"),
            "without_each": proof.get("without_each"),
            # For the review: these start as X in the four-valued simulation (spec PR-02).
            "uninitialized_states": proof.get("uninitialized_states", []),
            # Those that InFormal made for an assertion or another cover; the proof does not depend on them.
            "unrelated_states": proof.get("unrelated_states", []),
            # Those states at every clock of the baseline after the reset (none of them X, or no candidate).
            "states_after_reset": proof.get("states_after_reset"),
            # The invariant read back to RTL names; trusts InFormal's bit order (request F7).
            "invariant": proof.get("invariant"),
            # The invariant at every clock of the simulated states (spec PR-02); NOT_RUN without waveforms.
            "simulation_check": proof.get("simulation"),
            "evidence": evidence,
            "manifest": "manifest.json",
            "exclude_draft": {
                "kind": row["kind"],
                "point": row["name"],
                **point,
                "reason_class": None,
                "evidence": base,
                "note": "理由の分類、承認者、日時は人がレビューで書きます。manifest.json のハッシュも写してください",
            },
            "review": "PENDING",
            **({"regress": regression} if regression is not None else {}),
            **extra.get("fields", {}),
        })
        if confirmation:
            result[-1]["induction"] = confirmation
            result[-1]["checked_scope"] += induction.SCOPE
            if confirmation["requested_invariant"] is not None:
                result[-1]["helpers"] = [confirmation["requested_invariant"]]
    return result
