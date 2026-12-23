"""U2b: the certificate route with the fake shell and the fake checkers (acceptance P01–P13).

The fake shell answers like the real one for docs/example/fsm.sv: cp_10
covered with a trace, cp_11 unreachable with an invariant certificate. The
fake checkers confirm every certificate unless a scenario breaks one.
"""

from __future__ import annotations

import hashlib
import json
import unittest
from typing import Any

from support import PLAN, REPO, AnalyzeCase, sha256_file

PROOF = {"routes": ["certificate"], "timeout_s": 5}
CHECKED = ("UNREACHABLE", "CERTIFICATE_CHECKED")
REACHED = ("REACHABLE", "WITNESS_REPLAYED")
EN_LOW = "as_en_low: assume property (@(posedge clk) !en);\n"


class ProofCase(AnalyzeCase):
    def setUp(self) -> None:
        super().setUp()

        def change(doc: dict) -> None:
            doc["formal"]["assumption_roles"] = {}
            doc["proof"] = dict(PROOF)
        self.tree.edit(PLAN, change)

    def change_dut(self, text: str) -> None:
        """Append to the DUT as if the simulation had run with the new version: the coverage's design follows."""
        with open(self.tree.path("docs/example/fsm.sv"), "a", encoding="utf-8") as handle:
            handle.write(text)
        sources = [self.tree.path("docs/example/fsm.sv"), self.tree.path("docs/example/tb.sv")]
        design = hashlib.sha256(b"".join(p.read_bytes() for p in sources)).hexdigest()
        for mode in ("idle", "drive"):
            self.tree.edit(f"runs/example/{mode}.json", lambda doc: doc.update(design=design))

    def set_proof(self, **fields: Any) -> None:
        self.tree.edit(PLAN, lambda doc: doc["proof"].update(fields))

    def assert_proved(self, run: Any, code: int, name: str = "analyze") -> dict[str, Any]:
        """A finished analyze with a proof: exit code, manifest hashes and the candidates' hashes."""
        self.assertEqual(run.code, code, run.stdout + run.stderr)
        self.assertNotIn("内部エラー", run.stderr)  # Exit 3 must come from the verdicts, not from a crash.
        out = self.out(name)
        docs = self.documents(name)
        manifest, report = docs["manifest"], docs["report"]
        self.assertIs(manifest["complete"], True)
        self.assertEqual(report["exit_code"], code)
        files = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
        self.assertEqual({o["path"] for o in manifest["outputs"]}, files - {"manifest.json"})
        for output in manifest["outputs"]:
            self.assertEqual(output["sha256"], sha256_file(out / output["path"]), output["path"])
        for result in report["results"]:
            for path in result["evidence"]:
                self.assertTrue((out / path).is_dir(), path)
        for candidate in docs["review"]["candidates"]:
            self.assertEqual(candidate["review"], "PENDING")
            for item in candidate["evidence"]:
                self.assertEqual(item["sha256"], sha256_file(out / item["path"]), item["path"])
        ids = {c["id"] for c in docs["review"]["candidates"]}
        self.assertEqual(ids, {r["id"] for r in report["results"] if r.get("candidate")})
        self.assertTrue(ids <= {r["id"] for r in report["results"] if r["verdict"] == "UNREACHABLE"})
        return docs

    def rows(self, docs: dict[str, Any]) -> dict[str, dict[str, Any]]:
        return {r["id"]: r for r in docs["report"]["results"]}


class Proven(ProofCase):
    def test_p02_invariant_checked(self) -> None:
        before = self.tree.snapshot()
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        self.assertEqual(self.verdicts(docs), {"state_10": REACHED, "state_11": CHECKED})
        candidates = docs["review"]["candidates"]
        self.assertEqual([c["id"] for c in candidates], ["state_11"])
        candidate = candidates[0]
        row = docs["points"]["points"][1]
        for key in ("point_key", "model_key", "run_key"):
            self.assertEqual(candidate[key], row[key])
        self.assertEqual(candidate["route"], "certificate")
        self.assertIn("ビット展開", candidate["checked_scope"])  # P11 under D5: the scope is shown.
        self.assertEqual(candidate["scope"]["kind"], "none")
        self.assertEqual(candidate["exclude_draft"]["point"], "tb.dut.cp_11")
        self.assertIsNone(candidate["exclude_draft"]["reason_class"])
        state_11 = self.rows(docs)["state_11"]
        self.assertEqual(state_11["search"], {"verdict": "INCONCLUSIVE", "reason": "NO_WITNESS_WITHIN_BUDGET"})
        self.assertEqual(state_11["proof"]["check"], "VALID")
        self.assertEqual(self.tree.snapshot(), before)  # The coverage and every input stay as they were.
        self.assertEqual(len(self.launches(self.shell_log)), 1)
        tools = [call[0] for call in self.launches(self.checker_log)]
        self.assertEqual(tools.count("certifaiger"), 1)
        self.assertEqual(tools.count("aigsim"), 1)
        self.assertEqual(tools.count("kissat"), 4)

    def test_p13_without_the_baseline_rerun(self) -> None:
        docs = self.assert_proved(self.analyze(), 0)
        state_11 = self.rows(docs)["state_11"]
        self.assertEqual(self.verdicts(docs)["state_11"], CHECKED)
        self.assertIs(state_11["candidate"], False)
        self.assertEqual([w["code"] for w in state_11["withheld"]], ["BASELINE_NOT_RERUN"])
        self.assertEqual(docs["review"]["candidates"], [])

    def test_p13_parameters_not_declared(self) -> None:
        # Without kirimasim inspect (before P8 M1), only the plan's declaration confirms the parameters.
        self.change_dut("// a parameter would need a declaration\n")
        self.sim_scenario(inspect_exit=2)
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        self.assertEqual([w["code"] for w in self.rows(docs)["state_11"]["withheld"]], ["PARAMETERS_UNCONFIRMED"])
        self.set_formal(parameter_overrides={})
        docs = self.assert_proved(self.analyze("--rerun-baseline", out="declared"), 0, "declared")
        self.assertEqual([c["id"] for c in docs["review"]["candidates"]], ["state_11"])
        self.assertEqual(docs["review"]["candidates"][0]["parameters"], {"overrides": {}, "source": "plan"})

    def test_p13_parameters_confirmed_by_inspect(self) -> None:
        # kirimasim inspect finds the instance's parameters equal to the DUT's own (requirement K2).
        self.change_dut("// a parameter would need a declaration\n")
        width = [{"name": "W", "kind": "value", "local": False, "override": "none", "constType": "integral",
                  "value": {"bin": "01", "dec": "1"}}]
        self.sim_scenario(inspect_parameters={"simulation": width, "dut": width})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        candidate = docs["review"]["candidates"][0]
        self.assertEqual(candidate["parameters"], {"overrides": None, "source": "inspect"})
        self.assertIn("evidence/inspect/simulation.json", [e["path"] for e in candidate["evidence"]])
        # The same value given by assignment is still the DUT's own model.
        assigned = [dict(width[0], override="assignment")]
        self.sim_scenario(inspect_parameters={"simulation": assigned, "dut": width})
        docs = self.assert_proved(self.analyze("--rerun-baseline", out="assigned"), 0, "assigned")
        self.assertEqual([c["id"] for c in docs["review"]["candidates"]], ["state_11"])


class NotProven(ProofCase):
    def test_p01_raw_answer_without_certificate(self) -> None:
        self.shell_scenario(no_certificate=["cp_11"])
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 4)
        self.assertEqual(self.verdicts(docs)["state_11"], ("INCONCLUSIVE", "NO_CERTIFICATE"))
        self.assertEqual(self.rows(docs)["state_11"]["proof"]["status"], "unreachable")
        self.assertEqual(docs["review"]["candidates"], [])

    def test_shell_covers_what_the_search_missed(self) -> None:
        self.shell_scenario(statuses={"cp_11": "covered"})
        docs = self.assert_proved(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs)["state_11"], ("INCONCLUSIVE", "SHELL_COVERED"))
        self.assertEqual(self.rows(docs)["state_11"]["search"]["reason"], "NO_WITNESS_WITHIN_BUDGET")
        self.assertEqual(self.rows(docs)["state_11"]["proof"]["check"], "VALID")

    def test_undecided(self) -> None:
        self.shell_scenario(statuses={"cp_11": "undetermined"})
        docs = self.assert_proved(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs)["state_11"], ("INCONCLUSIVE", "NOT_PROVEN"))


class WrongProofs(ProofCase):
    """P05: a broken certificate is rejected, an unfinished check stays undecided."""

    def test_condition_satisfiable(self) -> None:
        self.checker_scenario(sat=["cp_11"])
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 3)
        self.assertEqual(self.verdicts(docs)["state_11"], ("ERROR", "CERTIFICATE_INVALID"))
        state_10 = self.rows(docs)["state_10"]
        self.assertEqual(self.verdicts(docs)["state_10"], REACHED)
        self.assertEqual(state_10["notices"], [{"backend": "proof", "verdict": "ERROR", "reason": "CERTIFICATE_INVALID"}])
        self.assertEqual(docs["review"]["candidates"], [])

    def test_certifaiger_refuses(self) -> None:
        self.checker_scenario(refuse=["cp_11"])
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 3)
        self.assertEqual(self.verdicts(docs)["state_11"], ("ERROR", "CERTIFICATE_INVALID"))

    def test_trace_not_confirmed(self) -> None:
        self.checker_scenario(bad_trace=["cp_10"])
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 3)
        self.assertEqual(self.verdicts(docs)["state_11"], ("ERROR", "CERTIFICATE_INVALID"))
        self.assertEqual(docs["review"]["candidates"], [])

    def test_check_out_of_time(self) -> None:
        self.set_proof(timeout_s=1)
        self.checker_scenario(slow=["cp_11"])
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 4)
        self.assertEqual(self.verdicts(docs)["state_11"], ("INCONCLUSIVE", "CERTIFICATE_CHECK_TIMEOUT"))
        self.assertEqual(docs["review"]["candidates"], [])


class Contradictions(ProofCase):
    def test_p09_proof_against_a_witness(self) -> None:
        self.shell_scenario(statuses={"cp_10": "unreachable"})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 3)
        self.assertEqual(self.verdicts(docs), {"state_10": ("DISAGREEMENT", "PROOF_AGAINST_WITNESS"),
                                               "state_11": CHECKED})
        state_11 = self.rows(docs)["state_11"]
        self.assertIs(state_11["candidate"], False)
        self.assertEqual([w["code"] for w in state_11["withheld"]], ["RUN_HAS_PROBLEMS"])
        self.assertEqual(docs["review"]["candidates"], [])

    def test_p09_proof_against_a_checker_witness(self) -> None:
        # The fork found a witness that the replay could not confirm: the proof still contradicts it.
        self.fork_scenario(vcd_replace=[["#10\n1!\n1%", "#10\n1!\n0%"]])
        self.shell_scenario(statuses={"cp_10": "unreachable"})
        docs = self.assert_proved(self.analyze(), 3)
        self.assertEqual(self.verdicts(docs)["state_10"], ("DISAGREEMENT", "PROOF_AGAINST_WITNESS"))

    def test_p06_proof_against_a_simulation_hit(self) -> None:
        self.tree.use_mode("drive")
        self.shell_scenario(statuses={"cp_10": "unreachable"})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 3)
        self.assertEqual(self.verdicts(docs), {"state_10": ("DISAGREEMENT", "PROOF_AGAINST_SIMULATION"),
                                               "state_11": CHECKED})
        self.assertEqual(docs["review"]["candidates"], [])


class Assumptions(ProofCase):
    """P08 and the run without the environment assumptions (P04)."""

    def setUp(self) -> None:
        super().setUp()
        self.change_dut(EN_LOW)
        self.set_formal(assumptions=["as_en_low"], assumption_roles={"as_en_low": "environment"},
                        required=["cp_10"])
        self.fork_scenario(report_patch={"assumptions": ["as_en_low"]},
                           property_patch={"cp_10": {"status": "INCONCLUSIVE", "sample": None, "vcd": None}})

    def test_p08_overconstrained(self) -> None:
        self.shell_scenario(statuses={"cp_10": "unreachable"}, disabled_statuses={"cp_10": "covered"})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 2)
        overconstrained = ("INCONSISTENT", "OVERCONSTRAINED")
        self.assertEqual(self.verdicts(docs), {"state_10": overconstrained, "state_11": overconstrained})
        self.assertEqual(docs["review"]["candidates"], [])
        launches = self.launches(self.shell_log)
        self.assertEqual(len(launches), 2)
        without = self.rows(docs)["state_10"]["proof"]["without_environment"]
        self.assertEqual(without["status"], "covered")
        self.assertEqual(without["disabled_assumptions"], ["as_en_low"])
        self.assertEqual(docs["report"]["analysis"]["proof"]["required"], {"cp_10": "UNREACHABLE"})
        tcl = (self.out() / without["evidence"] / "prove.tcl").read_text(encoding="utf-8")
        self.assertIn("assume -disable {fsm.as_en_low}\n", tcl)

    def test_conditional_proof(self) -> None:
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 4)
        self.assertEqual(self.verdicts(docs)["state_11"], CHECKED)
        candidate = docs["review"]["candidates"][0]
        self.assertEqual(candidate["scope"]["kind"], "environment")
        self.assertEqual(candidate["scope"]["assumptions"], [{"label": "as_en_low", "role": "environment"}])
        self.assertEqual(candidate["without_environment"]["status"], "unreachable")

    def test_each_environment_assumption(self) -> None:
        # Two environment assumptions: one run without both, and one run without each (spec PR-01).
        self.change_dut("as_any: assume property (@(posedge clk) 1);\n")
        self.set_formal(assumptions=["as_en_low", "as_any"],
                        assumption_roles={"as_en_low": "environment", "as_any": "environment"})
        self.fork_scenario(report_patch={"assumptions": ["as_en_low", "as_any"]},
                           property_patch={"cp_10": {"status": "INCONCLUSIVE", "sample": None, "vcd": None}})
        self.shell_scenario(disabled_by={"as_en_low": {"cp_11": "covered"}})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 4)
        self.assertEqual(len(self.launches(self.shell_log)), 4)
        candidate = docs["review"]["candidates"][0]
        self.assertEqual(candidate["without_environment"]["status"], "covered")
        each = candidate["without_each"]
        self.assertEqual((each["leans_on"], each["undecided"]), (["as_en_low"], []))
        # A cover the main run did not prove unreachable says nothing about leaning on an assumption.
        self.assertNotIn("leans_on", self.rows(docs)["state_10"]["proof"]["without_each"])
        self.assertEqual({a: r["status"] for a, r in each["runs"].items()},
                         {"as_en_low": "covered", "as_any": "unreachable"})
        self.assertEqual(each["runs"]["as_any"]["disabled_assumptions"], ["as_any"])
        tcl = (self.out() / each["runs"]["as_any"]["evidence"] / "prove.tcl").read_text(encoding="utf-8")
        self.assertIn("assume -disable {fsm.as_any}\n", tcl)
        self.assertNotIn("as_en_low", tcl.replace("UNR", ""))
        self.assertEqual(set(docs["report"]["analysis"]["proof"]["without_each"]), {"as_en_low", "as_any"})

    def test_one_environment_assumption_is_its_own_run(self) -> None:
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 4)
        self.assertEqual(len(self.launches(self.shell_log)), 2)
        candidate = docs["review"]["candidates"][0]
        self.assertEqual(candidate["without_each"]["runs"]["as_en_low"]["evidence"],
                         candidate["without_environment"]["evidence"])
        self.assertEqual(candidate["without_each"]["leans_on"], [])

    def test_required_not_confirmed(self) -> None:
        self.shell_scenario(statuses={"cp_10": "undetermined"})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 4)
        self.assertEqual(self.verdicts(docs)["state_11"], ("INCONCLUSIVE", "REQUIRED_NOT_CONFIRMED"))
        self.assertEqual(docs["review"]["candidates"], [])

    def test_environment_needs_required_covers(self) -> None:
        self.set_formal(required=[])
        self.assert_rejected(self.analyze(), 2, "formal.required", out="analyze")


class RequiredWithoutAssumptions(ProofCase):
    def test_p07_required_cover_unreachable(self) -> None:
        # Without assumptions a required cover proven unreachable is a design finding, not an overconstraint.
        self.set_formal(required=["cp_11"])
        run = self.analyze("--rerun-baseline")
        docs = self.assert_proved(run, 0)
        self.assertEqual(self.verdicts(docs)["state_11"], CHECKED)
        findings = docs["report"]["analysis"]["findings"]
        self.assertEqual([(f["kind"], f["id"]) for f in findings], [("required", "cp_11")])
        self.assertIn("必須の動作 cp_11", run.stdout)
        self.assertEqual([w["code"] for w in self.rows(docs)["state_11"]["withheld"]], ["REQUIRED_BEHAVIOUR"])
        self.assertEqual(docs["review"]["candidates"], [])


class ModelIdentity(ProofCase):
    """P10: a certificate of another model is not evidence for this one."""

    def check_error(self, reason: str) -> None:
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 3)
        self.assertEqual(self.verdicts(docs)["state_11"], ("ERROR", reason))
        self.assertEqual(docs["review"]["candidates"], [])

    def test_bad_property_of_another_cover(self) -> None:
        self.shell_scenario(bad_name={"cp_11": "fsm.cp_10"})
        self.check_error("PROOF_REPORT_INVALID")

    def test_bad_property_outside_the_dut(self) -> None:
        self.shell_scenario(bad_name={"cp_11": "fsm.other"})
        self.check_error("CERTIFICATE_MODEL_MISMATCH")

    def test_other_constraints(self) -> None:
        self.shell_scenario(constraints=["fsm.as_other"])
        self.check_error("ASSUMPTIONS_MISMATCH")

    def test_other_bit_level_model(self) -> None:
        self.shell_scenario(header="aig 9 1 3 0 0 1 0")
        self.check_error("CERTIFICATE_MODEL_MISMATCH")

    def test_model_of_another_run(self) -> None:
        self.shell_scenario(summary_patch={"cp_11": {"model": "/elsewhere/work/prop_2.btor2"}})
        self.check_error("PROOF_REPORT_INVALID")

    def test_dut_changed_during_the_proof(self) -> None:
        self.shell_scenario(dut_suffix="// changed\n")
        self.check_error("INPUT_CHANGED")

    def test_assumption_list(self) -> None:
        self.shell_scenario(assumptions=["as_hidden"])
        self.check_error("ASSUMPTIONS_MISMATCH")


class ShellFailures(ProofCase):
    def test_exit_code(self) -> None:
        self.shell_scenario(exit_code=1)
        docs = self.assert_proved(self.analyze(), 3)
        self.assertEqual(self.verdicts(docs)["state_11"], ("ERROR", "PROOF_FAILED"))

    def test_no_report(self) -> None:
        self.shell_scenario(probe=False)
        docs = self.assert_proved(self.analyze(), 3)
        self.assertEqual(self.verdicts(docs)["state_11"], ("ERROR", "PROOF_REPORT_INVALID"))

    def test_lists_missing(self) -> None:
        self.shell_scenario(drop_marks=["ENABLED"])
        docs = self.assert_proved(self.analyze(), 3)
        self.assertEqual(self.verdicts(docs)["state_11"], ("ERROR", "PROOF_REPORT_INVALID"))

    def test_timeout(self) -> None:
        self.set_proof(timeout_s=1)
        self.shell_scenario(sleep=10)
        docs = self.assert_proved(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs)["state_11"], ("INCONCLUSIVE", "PROOF_TIMEOUT"))
        self.assertEqual(self.verdicts(docs)["state_10"], REACHED)


class Soundness(ProofCase):
    """The independent review of 2026-12-14: ways to a wrong candidate, and crashes."""

    def test_certificate_files_of_another_cover(self) -> None:
        # cp_11's own certificate would be refused; its summary borrows cp_10's files instead.
        self.checker_scenario(refuse=["cp_11"])
        self.shell_scenario(no_certificate=["cp_10"],
                            summary_patch={"cp_11": {"file": "prop_1.btor2.trace",
                                                     "bit_level_model": "prop_1.btor2.model.aig"}})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 3)
        self.assertEqual(self.verdicts(docs)["state_11"], ("ERROR", "CERTIFICATE_MODEL_MISMATCH"))
        self.assertEqual(docs["review"]["candidates"], [])

    def test_bit_level_model_of_another_cover(self) -> None:
        self.shell_scenario(summary_patch={"cp_11": {"bit_level_model": "prop_1.btor2.model.aig"}})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 3)
        self.assertEqual(self.verdicts(docs)["state_11"], ("ERROR", "CERTIFICATE_MODEL_MISMATCH"))

    def test_reset_role_needs_required_covers(self) -> None:
        # An overconstraining assumption called reset must not skip the required covers.
        self.change_dut(EN_LOW)
        self.set_formal(assumptions=["as_en_low"], assumption_roles={"as_en_low": "reset"})
        self.assert_rejected(self.analyze(), 2, "formal.required", out="analyze")

    def test_unselected_hit_proven_unreachable(self) -> None:
        self.tree.use_mode("drive")
        self.tree.edit(PLAN, lambda d: d.update(targets=[t for t in d["targets"] if t["id"] == "state_11"]))
        self.shell_scenario(statuses={"cp_10": "unreachable"})
        run = self.analyze("--rerun-baseline")
        docs = self.assert_proved(run, 3)
        self.assertIn("所見: cp_10 は DISAGREEMENT（PROOF_AGAINST_SIMULATION）", run.stdout)
        state_11 = self.rows(docs)["state_11"]
        self.assertEqual(self.verdicts(docs)["state_11"], CHECKED)
        self.assertEqual(state_11["notices"], [{"backend": "proof", "verdict": "DISAGREEMENT",
                                                "reason": "PROOF_AGAINST_SIMULATION", "covers": ["cp_10"]}])
        findings = docs["report"]["analysis"]["findings"]
        self.assertEqual([(f["kind"], f["id"]) for f in findings], [("disagreement", "cp_10")])
        self.assertEqual([w["code"] for w in state_11["withheld"]], ["RUN_HAS_PROBLEMS"])
        self.assertEqual(docs["review"]["candidates"], [])

    def test_parameter_port_list_without_keyword(self) -> None:
        self.tree.edit_text("docs/example/fsm.sv", "module fsm(", "module fsm #(int W = 1) (")
        self.change_dut("")
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        self.assertEqual([w["code"] for w in self.rows(docs)["state_11"]["withheld"]], ["PARAMETERS_UNCONFIRMED"])

    def test_no_certs_directory(self) -> None:
        self.shell_scenario(no_certs=True)
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 4)
        self.assertEqual(self.verdicts(docs), {"state_10": REACHED, "state_11": ("INCONCLUSIVE", "NO_CERTIFICATE")})

    def test_summary_for_an_undecided_cover(self) -> None:
        probe = {"schema": "informal.shell/1", "top": "fsm", "summary": {}, "properties": [
            {"name": "fsm.cp_10", "kind": "cover", "status": "covered", "engine": "informal-bmc", "depth": 2},
            {"name": "fsm.cp_11", "kind": "cover", "status": "undetermined"}]}
        self.shell_scenario(probe=probe, summary_patch={"cp_11": {"verdict": None}})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 3)
        self.assertEqual(self.verdicts(docs)["state_11"], ("ERROR", "PROOF_REPORT_INVALID"))


class SoundnessBothCheckers(ProofCase):
    backends = ("informal", "native")

    def test_error_notice_holds_back_candidates(self) -> None:
        # The native witness of cp_10 fails its replay; the fork's replays, so cp_10 stays REACHABLE with a notice.
        self.native_scenario(property_patch={"cp_10": {"trace": [{"en": 1, "hi": 1, "lo": 1}] * 3}})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 3)
        self.assertEqual(self.verdicts(docs)["state_10"], REACHED)
        self.assertEqual(self.rows(docs)["state_10"]["notices"][0]["verdict"], "ERROR")
        self.assertEqual(self.verdicts(docs)["state_11"], CHECKED)
        self.assertEqual([w["code"] for w in self.rows(docs)["state_11"]["withheld"]], ["RUN_HAS_PROBLEMS"])
        self.assertEqual(docs["review"]["candidates"], [])


class FourStateGap(ProofCase):
    """Spec PR-02: where the two-valued proof may miss what the four-valued simulation does."""

    def test_free_input_in_the_model(self) -> None:
        # An X literal (or an undriven signal) becomes a free input of the model.
        self.shell_scenario(free_inputs=["informal_x_0"])
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        state_11 = self.rows(docs)["state_11"]
        self.assertEqual(self.verdicts(docs)["state_11"], CHECKED)
        self.assertEqual(state_11["proof"]["free_inputs"], ["informal_x_0"])
        self.assertEqual([w["code"] for w in state_11["withheld"]], ["FOUR_STATE_GAP"])
        self.assertEqual(docs["review"]["candidates"], [])

    def test_gap_in_the_elaborated_design(self) -> None:
        # modelgap reads the design as kirimasim elaborates it; tests/test_modelgap.py has the cases.
        text = (REPO / "tests" / "fixtures" / "modelgap" / "loop.sir").read_text(encoding="utf-8")
        for name, scenario, status, kind, words in (
                ("loop", {"sir": text}, "CHECKED", "LOOP", "組み合わせループ（d.a、d.b）"),
                ("old", {"sir": "", "sir_exit": 2}, "UNAVAILABLE", "UNAVAILABLE", "終了値 2"),
                ("other", {"sir": "sir 2 design{}\n"}, "UNAVAILABLE", "UNAVAILABLE", "sir 1 の形式ではありません")):
            with self.subTest(name=name):
                self.sim_scenario(**scenario)
                docs = self.assert_proved(self.analyze("--rerun-baseline", out=name), 0, name)
                self.assertEqual(self.verdicts(docs)["state_11"], CHECKED)
                self.assertEqual(self.verdicts(docs)["state_10"], ("REACHABLE", "WITNESS_REPLAYED"))
                record = docs["report"]["analysis"]["elaboration"]
                self.assertEqual((record["status"], [gap["kind"] for gap in record["gaps"]]), (status, [kind]))
                withheld = self.rows(docs)["state_11"]["withheld"]
                self.assertEqual([w["code"] for w in withheld], ["FOUR_STATE_GAP"])
                self.assertIn(words, withheld[0]["message"])
                self.assertEqual(docs["review"]["candidates"], [])

    def test_many_gaps_are_counted(self) -> None:
        text = (REPO / "tests" / "fixtures" / "modelgap" / "div.sir").read_text(encoding="utf-8")
        start = text.index("processes=[") + len("processes=[")
        process = text[start:text.index("];numScopes")]
        self.sim_scenario(sir=text.replace(process, ",".join(
            process.replace('name="d.assign0"', f'name="d.assign{i}"') for i in range(5))))
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        self.assertEqual(len(docs["report"]["analysis"]["elaboration"]["gaps"]), 5)
        self.assertIn("ほかに 2 件あります", self.rows(docs)["state_11"]["withheld"][0]["message"])

    def test_the_elaborated_design_is_evidence(self) -> None:
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        self.assertEqual(docs["report"]["analysis"]["elaboration"]["gaps"], [])
        cited = [e["path"] for e in docs["review"]["candidates"][0]["evidence"]]
        for name in ("dut.sv", "design.sir"):
            self.assertIn(f"evidence/elaboration/{name}", cited)
            self.assertIn(f"evidence/elaboration/{name}", [o["path"] for o in docs["manifest"]["outputs"]])

    def test_four_state_difference_in_another_replay(self) -> None:
        self.sim_scenario(flip=[{"sample": 1, "signal": "hi", "value": "x"}])
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 4)
        self.assertEqual(self.verdicts(docs)["state_10"], ("UNSUPPORTED", "FOUR_STATE_DIFFERENCE"))
        self.assertEqual([w["code"] for w in self.rows(docs)["state_11"]["withheld"]], ["FOUR_STATE_GAP"])
        self.assertEqual(docs["review"]["candidates"], [])

    def test_uninitialized_state_without_reset(self) -> None:
        self.shell_scenario(uninitialized=True)
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        state_11 = self.rows(docs)["state_11"]
        self.assertEqual(state_11["proof"]["uninitialized_states"], ["fsm.hi", "fsm.lo"])
        self.assertEqual([w["code"] for w in state_11["withheld"]], ["UNINITIALIZED_STATE"])

    def test_uninitialized_state_with_reset(self) -> None:
        # With a reset assumption the states are listed for the review instead.
        self.reset_with_uninitialized_states()
        self.shell_scenario(uninitialized=True)
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        candidate = docs["review"]["candidates"][0]
        self.assertEqual(candidate["id"], "state_11")
        self.assertEqual(candidate["uninitialized_states"], ["fsm.hi", "fsm.lo"])
        self.assertEqual(candidate["scope"]["kind"], "reset")
        after = candidate["states_after_reset"]
        self.assertEqual((after["state"], after["wave"], after["x"], after["missing"], after["internal"]),
                         ("CONSISTENT", "evidence/baseline/wave.vcd", [], [], []))

    def reset_with_uninitialized_states(self) -> None:
        self.change_dut("as_reset: assume property (@(posedge clk) 1'b1);\n")
        self.set_formal(assumptions=["as_reset"], assumption_roles={"as_reset": "reset"}, required=["cp_10"])
        self.fork_scenario(report_patch={"assumptions": ["as_reset"]})

    def test_uninitialized_state_x_after_the_reset(self) -> None:
        # The reset assumption does not set hi: it is X at a clock after the reset set lo (PR-02).
        self.reset_with_uninitialized_states()
        self.shell_scenario(uninitialized=True, cert_bad={"cp_11": "lo"})
        self.sim_scenario(baseline_flip=[{"sample": 3, "signal": "hi", "value": "x"}])
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        state_11 = self.rows(docs)["state_11"]
        self.assertEqual(self.verdicts(docs)["state_11"], CHECKED)
        self.assertEqual([w["code"] for w in state_11["withheld"]], ["UNINITIALIZED_STATE"])
        self.assertIn("fsm.hi", state_11["withheld"][0]["message"])
        after = state_11["proof"]["states_after_reset"]
        self.assertEqual((after["state"], after["x"], after["missing"]), ("X_AFTER_RESET", ["fsm.hi"], []))
        self.assertEqual(docs["review"]["candidates"], [])
        # X after the reset, though the test sets it again before the end: still held back.
        self.sim_scenario(baseline_flip=[{"sample": 1, "signal": "hi", "value": "x"}])
        docs = self.assert_proved(self.analyze("--rerun-baseline", out="loaded"), 0, "loaded")
        after = self.rows(docs)["state_11"]["proof"]["states_after_reset"]
        self.assertEqual((after["state"], after["x"]), ("X_AFTER_RESET", ["fsm.hi"]))
        self.assertEqual(docs["review"]["candidates"], [])
        # X only before the reset (every state X at the first clock): this rule does not hold it back.
        # (The invariant cannot be read at that clock, so P15 does: FOUR_STATE_GAP.)
        self.sim_scenario(baseline_flip=[{"sample": 0, "signal": "hi", "value": "x"},
                                         {"sample": 0, "signal": "lo", "value": "x"}])
        docs = self.assert_proved(self.analyze("--rerun-baseline", out="before"), 0, "before")
        state_11 = self.rows(docs)["state_11"]
        after = state_11["proof"]["states_after_reset"]
        self.assertEqual((after["state"], after["reset_edge"] > 0), ("CONSISTENT", True))
        self.assertEqual([w["code"] for w in state_11["withheld"]], ["FOUR_STATE_GAP"])

    def test_history_of_an_unrelated_assertion(self) -> None:
        # InFormal makes a register for the $past or |=> of an assertion. Neither the cover nor an assumption
        # reads it, so the proof does not depend on it (issue #6). The states of the DUT are still checked.
        self.reset_with_uninitialized_states()
        past = {"informal_past_0": "assertion"}
        self.shell_scenario(uninitialized=True, history=past)
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        candidate = docs["review"]["candidates"][0]
        self.assertEqual(candidate["uninitialized_states"], ["fsm.hi", "fsm.lo", "informal_past_0"])
        self.assertEqual(candidate["unrelated_states"], ["informal_past_0"])
        after = candidate["states_after_reset"]
        self.assertEqual((after["state"], after["internal"]), ("CONSISTENT", []))
        self.shell_scenario(uninitialized=True, history=past, cert_bad={"cp_11": "lo"})
        self.sim_scenario(baseline_flip=[{"sample": 3, "signal": "hi", "value": "x"}])
        docs = self.assert_proved(self.analyze("--rerun-baseline", out="design"), 0, "design")
        self.assertEqual([w["code"] for w in self.rows(docs)["state_11"]["withheld"]], ["UNINITIALIZED_STATE"])
        self.assertEqual(self.rows(docs)["state_11"]["proof"]["states_after_reset"]["x"], ["fsm.hi"])

    def test_history_without_a_reset_assumption(self) -> None:
        self.shell_scenario(history={"informal_past_0": "assertion"})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        candidate = docs["review"]["candidates"][0]
        self.assertEqual((candidate["id"], candidate["unrelated_states"]), ("state_11", ["informal_past_0"]))
        self.assertIsNone(candidate["states_after_reset"])

    def test_history_alone_with_a_reset_assumption(self) -> None:
        # Every state of the DUT has an initial value: nothing is left to look for after the reset.
        self.reset_with_uninitialized_states()
        self.shell_scenario(history={"informal_past_0": "assertion"})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        candidate = docs["review"]["candidates"][0]
        self.assertEqual(candidate["uninitialized_states"], ["informal_past_0"])
        self.assertIsNone(candidate["states_after_reset"])

    def test_history_of_an_assumption(self) -> None:
        self.reset_with_uninitialized_states()
        self.shell_scenario(history={"informal_past_0": "assertion", "informal_past_1": "assumption"})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        state_11 = self.rows(docs)["state_11"]
        self.assertEqual(self.verdicts(docs)["state_11"], CHECKED)
        self.assertEqual([w["code"] for w in state_11["withheld"]], ["UNINITIALIZED_STATE"])
        self.assertIn("informal_past_1", state_11["withheld"][0]["message"])
        self.assertNotIn("informal_past_0", state_11["withheld"][0]["message"])
        self.assertEqual(state_11["proof"]["states_after_reset"]["internal"], ["informal_past_1"])
        self.assertEqual(docs["review"]["candidates"], [])

    def test_only_the_registers_of_informal_are_left_out(self) -> None:
        # In the fake's model the cover reads neither hi nor lo, nor a state with another name.
        self.shell_scenario(uninitialized=True, history={"informal_other_0": "assertion",
                                                         "fsm.informal_past_0": "assertion"})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        state_11 = self.rows(docs)["state_11"]
        self.assertEqual(state_11["proof"]["unrelated_states"], [])
        for name in ("fsm.hi", "fsm.lo", "informal_other_0", "fsm.informal_past_0"):
            self.assertIn(name, state_11["withheld"][0]["message"])
        self.assertEqual(docs["review"]["candidates"], [])

    def test_uninitialized_state_not_checked(self) -> None:
        # The check cannot run (a baseline waveform UNR cannot read): no candidate either (fail closed).
        self.reset_with_uninitialized_states()
        self.shell_scenario(uninitialized=True, cert_bad={"cp_11": "lo"})
        self.sim_scenario(baseline_wave_text="not a waveform\n")
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        state_11 = self.rows(docs)["state_11"]
        self.assertEqual(state_11["proof"]["states_after_reset"]["state"], "NOT_RUN")
        self.assertIn("UNINITIALIZED_STATE", [w["code"] for w in state_11["withheld"]])
        self.assertEqual(docs["review"]["candidates"], [])

    def test_hit_not_confirmed_under_assumptions(self) -> None:
        # Every cover the simulation hit must be reached again under the assumptions.
        self.tree.use_mode("drive")
        self.tree.edit(PLAN, lambda d: d.update(targets=[t for t in d["targets"] if t["id"] == "state_11"]))
        self.change_dut("as_reset: assume property (@(posedge clk) 1'b1);\n")
        self.set_formal(assumptions=["as_reset"], assumption_roles={"as_reset": "reset"}, required=["cp_10"])
        self.fork_scenario(report_patch={"assumptions": ["as_reset"]})
        self.shell_scenario(statuses={"cp_10": "undetermined"})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 4)
        self.assertEqual(self.verdicts(docs)["state_11"], ("INCONCLUSIVE", "REQUIRED_NOT_CONFIRMED"))
        self.assertEqual(docs["report"]["analysis"]["proof"]["hits"], {"cp_10": "NOT_CONFIRMED"})


class InvariantAgainstSimulation(ProofCase):
    """Spec PR-02: the checked invariant at every clock of the baseline re-run and the replays."""

    def simulation(self, docs: dict[str, Any], point: str = "state_11") -> dict[str, Any]:
        return self.rows(docs)[point]["proof"]["simulation"]

    def test_consistent(self) -> None:
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        simulated = self.simulation(docs)
        self.assertEqual(simulated["state"], "CONSISTENT")
        baseline = simulated["waves"][0]
        self.assertEqual(baseline["wave"], "evidence/baseline/wave.vcd")
        self.assertEqual((baseline["edges"], baseline["checked"]), (4, 4))
        # The replays of state_10's witness are simulated runs of the same DUT too.
        self.assertTrue(any("/replay/replay-" in w["wave"] for w in simulated["waves"]))
        candidate = docs["review"]["candidates"][0]
        self.assertEqual(candidate["invariant"]["bad"], "hi & lo")
        self.assertEqual(candidate["simulation_check"]["state"], "CONSISTENT")
        # The baseline re-run wrote the waveform of the DUT instance only.
        self.assertIn("--wave-scope=tb.dut", json.dumps(docs["report"]["analysis"]["baseline"]["execution"]))

    def test_violated(self) -> None:
        # The baseline goes through hi = lo = 1, which the invariant excludes: the model and the DUT differ.
        self.sim_scenario(baseline_flip=[{"sample": 1, "signal": "hi", "value": "1"},
                                         {"sample": 1, "signal": "lo", "value": "1"}])
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 3)
        self.assertEqual(self.verdicts(docs)["state_11"], ("DISAGREEMENT", "INVARIANT_AGAINST_SIMULATION"))
        simulated = self.simulation(docs)
        self.assertEqual(simulated["state"], "VIOLATED")
        self.assertEqual(simulated["waves"][0]["violations"], [1])
        self.assertEqual(docs["review"]["candidates"], [])

    def test_undetermined(self) -> None:
        self.sim_scenario(baseline_flip=[{"sample": 2, "signal": "hi", "value": "x"},
                                         {"sample": 2, "signal": "lo", "value": "1"}])
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        state_11 = self.rows(docs)["state_11"]
        self.assertEqual(self.verdicts(docs)["state_11"], CHECKED)
        self.assertEqual(self.simulation(docs)["waves"][0]["undetermined"], [2])
        self.assertEqual([w["code"] for w in state_11["withheld"]], ["FOUR_STATE_GAP"])
        self.assertIn("evidence/baseline/wave.vcd のクロック 2", state_11["withheld"][0]["message"])
        self.assertEqual(docs["review"]["candidates"], [])

    def test_states_outside_the_assumptions(self) -> None:
        # Every model constraint is !en here. Once the simulation drives en = 1, the states after it are
        # outside what the proof speaks of, and hi = lo = 1 there is no violation.
        self.change_dut("as_idle: assume property (@(posedge clk) !en);\n")
        self.set_formal(assumptions=["as_idle"], assumption_roles={"as_idle": "environment"}, required=["cp_10"])
        self.fork_scenario(report_patch={"assumptions": ["as_idle"]})
        self.sim_scenario(baseline_flip=[{"sample": 1, "signal": "en", "value": "1"},
                                         {"sample": 2, "signal": "hi", "value": "1"},
                                         {"sample": 2, "signal": "lo", "value": "1"}])
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        baseline = self.simulation(docs)["waves"][0]
        self.assertEqual((baseline["left_scope"], baseline["checked"], baseline["violations"]), (1, 1, []))
        self.assertEqual(self.verdicts(docs)["state_11"], CHECKED)

    def test_without_baseline(self) -> None:
        # No re-run, no waveform of the original test; the replays are still checked.
        docs = self.assert_proved(self.analyze(), 0)
        waves = self.simulation(docs)["waves"]
        self.assertTrue(waves)
        self.assertFalse(any(w["wave"].startswith("evidence/baseline/") for w in waves))


class PlanChecks(ProofCase):
    def test_roles_required(self) -> None:
        self.tree.edit(PLAN, lambda doc: doc["formal"].pop("assumption_roles"))
        self.assert_rejected(self.analyze(), 2, "assumption_roles", out="analyze")

    def test_induction_requires_independent_certificates(self) -> None:
        self.set_proof(routes=["induction"])
        self.assert_rejected(self.analyze(), 2, "certificate", out="analyze")

    def test_required_must_be_a_cover(self) -> None:
        self.set_formal(required=["cp_99"])
        self.assert_rejected(self.analyze(), 2, "cp_99", out="analyze")

    def test_overrides_must_be_empty(self) -> None:
        self.set_formal(parameter_overrides={"WIDTH": 4})
        self.assert_rejected(self.analyze(), 2, "parameter_overrides", out="analyze")

    def test_unknown_proof_field(self) -> None:
        self.set_proof(depth=10)
        self.assert_rejected(self.analyze(), 2, "proof.depth", out="analyze")

    def test_checkers_needed(self) -> None:
        self.extra_env["PROOF_TOOLS"] = ""  # Empty, not unset: the caller's environment may name real tools.
        self.assert_rejected(self.analyze(), 2, "PROOF_TOOLS", out="analyze")

    def test_checkers_incomplete(self) -> None:
        (self.tools / "kissat" / "build" / "kissat").unlink()
        self.assert_rejected(self.analyze(), 2, "kissat", out="analyze")

    def test_without_proof_nothing_is_proven(self) -> None:
        self.tree.edit(PLAN, lambda doc: doc.pop("proof"))
        docs = self.assert_analyzed(self.analyze("--rerun-baseline"), 4)
        self.assertNotIn("proof", docs["report"]["analysis"])
        self.assertEqual(self.launches(self.shell_log), [])


if __name__ == "__main__":
    unittest.main()
