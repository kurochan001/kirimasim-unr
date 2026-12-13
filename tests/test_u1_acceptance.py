"""Acceptance tests B01-B04, B06 and B08-B16 of docs/acceptance.ja.md (U1a, InFormal only).

The fork and kirimasim are the fakes of tests/fakes: the fork answers like
the real one for the example, and the simulator runs a hand-written model
of docs/example/fsm.sv. B05 and B07 need both backends and belong to U1b.
"""

from __future__ import annotations

import json
import unittest

from support import PLAN, U1_FIXTURES, AnalyzeCase

IDLE = {"state_10": ("INCONCLUSIVE", "NO_WITNESS_WITHIN_BUDGET"),
        "state_11": ("INCONCLUSIVE", "NO_WITNESS_WITHIN_BUDGET")}
REACHED = {"state_10": ("REACHABLE", "WITNESS_REPLAYED"),
           "state_11": ("INCONCLUSIVE", "NO_WITNESS_WITHIN_BUDGET")}
ASSERT_LINE = "  ap_never_10: assert property (@(posedge clk) !(hi && !lo));\n"


class B01ShortDepth(AnalyzeCase):
    def test_depth_two_finds_nothing(self) -> None:
        self.set_formal(depth=2)
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs), IDLE)
        launches = self.launches(self.fork_log)
        self.assertEqual(len(launches), 1)
        self.assertEqual(launches[0][:2], ["fsm", "2"])
        self.assertEqual(self.launches(self.sim_log), [], "到達例がないのに再生しました")
        for row in docs["report"]["results"]:
            self.assertIn("到達不能の根拠にはなりません", row["message"])


class B02Reached(AnalyzeCase):
    def check(self, depth: int) -> None:
        self.set_formal(depth=depth)
        name = f"analyze-{depth}"
        docs = self.assert_analyzed(self.analyze(out=name), 4, name)
        self.assertEqual(self.verdicts(docs), REACHED)
        results = {r["id"]: r for r in docs["report"]["results"]}
        self.assertEqual(results["state_10"]["backends"]["informal"],
                         {"depth": depth, "status": "COVERED", "sample": 2, "witness": "REPLAYED"})
        evidence = self.out(name) / results["state_10"]["evidence"][1]
        check = json.loads((evidence / "check.json").read_text(encoding="utf-8"))
        self.assertEqual(check["sample"], 2)
        self.assertEqual(check["reach_time"]["counts"], [
            {"edges": 2, "attempts": 2, "successes": 0},
            {"edges": 3, "attempts": 3, "successes": 1},
        ])
        self.assertEqual([s["values"] for s in check["states"]], [
            {"en": "1", "hi": "0", "lo": "0"},
            {"en": "1", "hi": "0", "lo": "1"},
            {"en": "1", "hi": "1", "lo": "0"},
        ])
        for edges in (2, 3):
            replay = evidence / "replay" / f"replay-{edges}"
            for file in ("dut.sv", "tb.sv", "result.json", "coverage.json", "wave.vcd"):
                self.assertTrue((replay / file).is_file(), f"replay-{edges}/{file}")
            self.assertEqual((replay / "dut.sv").read_bytes(), self.tree.path("docs/example/fsm.sv").read_bytes())
        tops = [next(a for a in argv if a.startswith("--top=")) for argv in self.launches(self.sim_log)]
        self.assertEqual(tops, ["--top=kirimasim_unr_replay"] * 2)
        for argv in self.launches(self.sim_log):
            self.assertIn("--state=4", argv)
            self.assertIn("--fail-on-error", argv)

    def test_depth_three(self) -> None:
        self.check(3)

    def test_depth_twenty(self) -> None:
        self.check(20)


class B03SelectedOnly(AnalyzeCase):
    def test_fork_exit_four_does_not_decide(self) -> None:
        self.tree.edit(PLAN, lambda doc: doc.update(targets=doc["targets"][:1]))
        docs = self.assert_analyzed(self.analyze(), 0)
        self.assertEqual(self.verdicts(docs), {"state_10": REACHED["state_10"]})
        backend = docs["report"]["analysis"]["backends"]["informal"]
        self.assertEqual((backend["status"], backend["exit_code"]), ("INCONCLUSIVE", 4))


class B04AlreadyHit(AnalyzeCase):
    def test_no_launch(self) -> None:
        self.tree.use_mode("drive")
        self.tree.edit(PLAN, lambda doc: doc.update(targets=doc["targets"][:1]))
        self.extra_env["FORK"] = str(self.base / "missing")
        docs = self.assert_analyzed(self.analyze(), 0)
        self.assertEqual(self.verdicts(docs), {"state_10": ("NOT_RUN", "ALREADY_HIT")})
        self.assertEqual(self.launches(self.fork_log), [])
        self.assertEqual(self.launches(self.sim_log), [])
        self.assertFalse((self.out() / "evidence").exists())


class B06BrokenEvidence(AnalyzeCase):
    def check(self, reason: str, **scenario) -> None:
        self.set_formal(depth=3)
        self.fork_scenario(**scenario)
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(self.verdicts(docs)["state_10"], ("ERROR", reason))

    def test_witness_deleted(self) -> None:
        self.check("WITNESS_MISSING", remove=["work/fsm.cp_10.vcd"])

    def test_path_outside_the_run(self) -> None:
        self.check("REPORT_INVALID", property_patch={"cp_10": {"vcd": "../../outside.vcd"}})

    def test_link_outside_the_run(self) -> None:
        outside = self.base / "outside.vcd"
        outside.write_bytes((U1_FIXTURES / "fsm.cp_10.vcd").read_bytes())
        self.set_formal(depth=3)
        self.fork_scenario(symlinks={"work/fsm.cp_10.vcd": str(outside)})
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(set(self.verdicts(docs).values()), {("ERROR", "EVIDENCE_UNSAFE")})
        self.assertFalse((self.out() / docs["report"]["analysis"]["backends"]["informal"]["evidence"]
                          / "informal" / "work" / "fsm.cp_10.vcd").exists())

    def test_state_changed(self) -> None:
        self.check("REPLAY_MISMATCH", vcd_replace=[["#10\n1!\n1%", "#10\n1!\n0%"]])

    def test_input_changed(self) -> None:
        self.check("REPLAY_MISMATCH", vcd_replace=[["1#\n0$", "0#\n0$"]])

    def test_sample_changed(self) -> None:
        self.check("WITNESS_INVALID", property_patch={"cp_10": {"sample": 1}})

    def test_reach_shifted_one_cycle(self) -> None:
        self.check("WITNESS_INVALID", vcd_replace=[["0%\n1&\n", "0%\n"], ["#30", "#30\n1&"]])

    def test_value_not_two_state(self) -> None:
        self.check("WITNESS_INVALID", vcd_replace=[["#10\n1!\n1%", "#10\n1!\nx%"]])


class B08Assumptions(AnalyzeCase):
    def test_legal_paths_end(self) -> None:
        self.set_formal(depth=4, assumptions=["as_on"])
        self.fork_scenario(report_patch={"status": "INCONSISTENT", "assumption_depth_raw": 2,
                                         "assumptions": ["as_on"]})
        docs = self.assert_analyzed(self.analyze(), 2)
        self.assertEqual(self.verdicts(docs), {"state_10": ("INCONSISTENT", "LEGAL_PATHS_END"),
                                               "state_11": ("INCONSISTENT", "LEGAL_PATHS_END")})
        state_10 = docs["report"]["results"][0]
        self.assertEqual(state_10["backends"]["informal"]["witness"], "REPLAYED")
        self.assertEqual(len(state_10["evidence"]), 2, "矛盾の前の到達例を残していません")

    def test_assumption_missing_from_report(self) -> None:
        self.set_formal(depth=3, assumptions=["as_on"])
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(set(self.verdicts(docs).values()), {("ERROR", "ASSUMPTIONS_MISMATCH")})

    def test_broken_report(self) -> None:
        self.set_formal(depth=3)
        self.fork_scenario(files={"report.json": "{\"schema\": "})
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(set(self.verdicts(docs).values()), {("ERROR", "REPORT_INVALID")})


class B09BadReport(AnalyzeCase):
    def check(self, reason: str, **scenario) -> None:
        self.set_formal(depth=3)
        self.fork_scenario(**scenario)
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(set(self.verdicts(docs).values()), {("ERROR", reason)})

    def test_empty_properties(self) -> None:
        self.check("REPORT_INVALID", report_patch={"properties": [], "status": "COVERED"}, exit_code=0)

    def test_duplicate_label(self) -> None:
        self.check("REPORT_INVALID",
                   extra_properties=[{"id": "cp_11", "kind": "cover", "status": "INCONCLUSIVE"}])

    def test_other_top(self) -> None:
        self.check("REPORT_INVALID", report_patch={"top": "other"})

    def test_other_depth(self) -> None:
        self.check("REPORT_INVALID", report_patch={"depth": 5})

    def test_exit_code_mismatch(self) -> None:
        self.check("REPORT_INVALID", exit_code=0)

    def test_engine_failure(self) -> None:
        self.check("BACKEND_FAILED", report=False, exit_code=3)

    def test_missing_cover(self) -> None:
        self.check("PROPERTY_INVENTORY_MISMATCH", property_patch={"cp_11": None})

    def test_extra_cover(self) -> None:
        self.check("PROPERTY_INVENTORY_MISMATCH",
                   extra_properties=[{"id": "cp_99", "kind": "cover", "status": "INCONCLUSIVE"}])

    def test_design_changed_during_the_run(self) -> None:
        self.check("INPUT_CHANGED", design_suffix="// changed\n")


class B10AssertAndCover(AnalyzeCase):
    def setUp(self) -> None:
        super().setUp()
        self.tree.edit_text("docs/example/fsm.sv", "endmodule", ASSERT_LINE.lstrip() + "endmodule")
        self.tree.edit_text("docs/example/fsm.sv", "ap_never_10", "  ap_never_10")
        self.set_formal(depth=3)

    def test_assert_is_a_finding(self) -> None:
        witness = (U1_FIXTURES / "fsm.cp_10.vcd").read_text(encoding="utf-8")
        self.fork_scenario(
            extra_properties=[{"id": "ap_never_10", "kind": "assert", "status": "FAILED", "sample": 2,
                               "vcd": "work/fsm.ap_never_10.vcd"}],
            files={"work/fsm.ap_never_10.vcd": witness.replace("fsm.cp_10", "fsm.ap_never_10")})
        self.sim_scenario(assert_fail_line=14)
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs), REACHED)
        findings = docs["report"]["analysis"]["findings"]
        self.assertEqual([(f["id"], f["status"], f["sample"]) for f in findings], [("ap_never_10", "FAILED", 2)])
        self.assertEqual(docs["report"]["analysis"]["backends"]["informal"]["status"], "FAILED")
        state_10 = docs["report"]["results"][0]
        check = json.loads((self.out() / state_10["evidence"][1] / "check.json").read_text(encoding="utf-8"))
        self.assertEqual(check["assert_failures"], [{"label": "ap_never_10", "line": 14}])
        self.assertEqual(self.tree.read(PLAN)["formal"]["assumptions"], [])
        self.assertEqual(len(self.launches(self.fork_log)), 1)

    def test_failed_assumption_is_an_error(self) -> None:
        self.tree.edit_text("docs/example/fsm.sv", "ap_never_10: assert", "as_never_10: assume")
        self.set_formal(assumptions=["as_never_10"])
        self.fork_scenario(report_patch={"assumptions": ["as_never_10"]})
        self.sim_scenario(assert_fail_line=14)
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(self.verdicts(docs)["state_10"], ("ERROR", "WITNESS_VIOLATES_ASSUMPTION"))

    def test_unknown_failure_is_an_error(self) -> None:
        self.sim_scenario(assert_fail_line=14)
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(self.verdicts(docs)["state_10"], ("ERROR", "REPLAY_FAILED"))


class B11Unsupported(AnalyzeCase):
    def test_explicit_x(self) -> None:
        self.tree.edit_text("docs/example/fsm.sv", "hi <= !hi && lo;", "hi <= 1'bx;")
        self.set_formal(depth=3)
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs)["state_10"], ("UNSUPPORTED", "FOUR_STATE_DIFFERENCE"))

    def test_second_clock(self) -> None:
        self.tree.edit_text("docs/example/fsm.sv", "@(posedge clk) begin", "@(posedge clk or negedge en) begin")
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(set(self.verdicts(docs).values()), {("UNSUPPORTED", "CLOCK_NOT_SUPPORTED")})
        self.assertEqual(self.launches(self.fork_log), [])

    def test_unresolved_module(self) -> None:
        self.fork_scenario(report=False, exit_code=2)
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(set(self.verdicts(docs).values()), {("UNSUPPORTED", "BACKEND_REJECTED_INPUT")})

    def test_temporal_cover(self) -> None:
        self.tree.edit_text("docs/example/fsm.sv", "hi && !lo);", "hi ##1 !lo);")
        self.set_formal(depth=3)
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs), {"state_10": ("UNSUPPORTED", "COVER_NOT_SINGLE_SAMPLE"),
                                               "state_11": IDLE["state_11"]})


class B12FreeInitialState(AnalyzeCase):
    def test_witness_needs_initial_state(self) -> None:
        self.tree.edit_text("docs/example/fsm.sv", "logic hi = 1'b0;", "logic hi;")
        self.tree.edit_text("docs/example/fsm.sv", "logic lo = 1'b0;", "logic lo;")
        self.set_formal(depth=3)
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs)["state_10"], ("INCONCLUSIVE", "WITNESS_NEEDS_INITIAL_STATE"))


class B13FormalInputs(AnalyzeCase):
    def test_input_left_out(self) -> None:
        self.set_formal(depth=3, inputs=[])
        docs = self.assert_analyzed(self.analyze(), 2)
        self.assertEqual(self.verdicts(docs)["state_10"], ("MAPPING_ERROR", "FORMAL_INPUTS_MISMATCH"))

    def test_input_that_does_not_exist(self) -> None:
        self.set_formal(depth=3, inputs=[{"name": "en", "width": 1}, {"name": "go", "width": 1}])
        docs = self.assert_analyzed(self.analyze(), 2)
        self.assertEqual(self.verdicts(docs)["state_10"], ("MAPPING_ERROR", "FORMAL_INPUTS_MISMATCH"))

    def test_width_two(self) -> None:
        self.set_formal(depth=3, inputs=[{"name": "en", "width": 2}])
        self.assert_rejected(self.analyze(), 2, "formal.inputs[0].width", out="analyze")


class B14ReachTime(AnalyzeCase):
    def check(self, **scenario) -> None:
        self.set_formal(depth=3)
        self.sim_scenario(**scenario)
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(self.verdicts(docs)["state_10"], ("ERROR", "REACH_TIME_MISMATCH"))

    def test_difference_zero(self) -> None:
        self.check(successes_by_edges={"2": {"cp_10": 1}})

    def test_difference_two(self) -> None:
        self.check(successes_by_edges={"3": {"cp_10": 2}})

    def test_attempts(self) -> None:
        self.check(attempts_delta=1)


class B15Baseline(AnalyzeCase):
    def test_same_run(self) -> None:
        docs = self.assert_analyzed(self.analyze("--rerun-baseline"), 4)
        baseline = docs["report"]["analysis"]["baseline"]
        self.assertEqual(baseline["differences"], [])
        self.assertTrue((self.out() / "evidence" / "baseline" / "coverage.json").is_file())
        self.assertIn("--top=tb", self.launches(self.sim_log)[0])

    def test_testbench_changed(self) -> None:
        self.tree.edit_text("docs/example/tb.sv", "module tb;", "module tb; // changed")
        self.assert_rejected(self.analyze("--rerun-baseline"), 2, "design", out="analyze")
        self.assertEqual(self.launches(self.fork_log), [])

    def test_counters_changed(self) -> None:
        self.sim_scenario(baseline_successes_delta=1)
        self.assert_rejected(self.analyze("--rerun-baseline"), 2, "directives", out="analyze")


class B16InternalBudget(AnalyzeCase):
    def test_budget_is_recorded(self) -> None:
        self.set_formal(depth=2, timeout_s=86400)
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs), IDLE)
        backend = docs["report"]["analysis"]["backends"]["informal"]
        self.assertEqual(backend["internal_budget"], {"per_property_s": 3, "prove_total_s": 25})
        invocation = json.loads((self.out() / backend["evidence"] / "invocation.json").read_text(encoding="utf-8"))
        self.assertEqual(invocation["internal_budget"], backend["internal_budget"])
        for row in docs["report"]["results"]:
            self.assertNotIn("86400", row["message"])
            self.assertNotIn("DISAGREEMENT", row["verdict"])

    def test_outer_timeout_stops_the_fork(self) -> None:
        self.set_formal(depth=3, timeout_s=1)
        self.fork_scenario(sleep=30)
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(set(self.verdicts(docs).values()), {("INCONCLUSIVE", "TIMEOUT")})
        backend = docs["report"]["analysis"]["backends"]["informal"]
        self.assertTrue(backend["timed_out"])


class NativeIsU1b(AnalyzeCase):
    def test_both_backends_are_not_implemented(self) -> None:
        self.set_formal(backends=["informal", "native"])
        self.assert_rejected(self.analyze(), 3, "U1b", out="analyze")
        self.assertEqual(self.launches(self.fork_log), [])

    def test_missing_fork(self) -> None:
        del self.extra_env["FORK"]
        self.extra_env["FORK"] = ""
        self.assert_rejected(self.analyze(), 2, "FORK", out="analyze")


if __name__ == "__main__":
    unittest.main()
