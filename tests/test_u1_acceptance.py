"""Acceptance tests B01-B16 of docs/acceptance.ja.md (U1a with the fork alone, U1b with both checkers).

The checkers and kirimasim are the fakes of tests/fakes: the checkers
answer like the real ones for the example, and the simulator runs a
hand-written model of docs/example/fsm.sv. The B tests other than B05 and
B07 use the fork alone; ``BothCheckers`` repeats the main ones with both.
"""

from __future__ import annotations

import json
import unittest

from fakes.fake_fork import fsm_witness_vcd
from support import PLAN, AnalyzeCase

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
        record = results["state_10"]["backends"]["informal"]
        self.assertEqual({k: record[k] for k in ("depth", "status", "sample", "witness")},
                         {"depth": depth, "status": "COVERED", "sample": 2, "witness": "REPLAYED"})
        self.assertEqual(results["state_10"]["evidence"], sorted([record["search"], record["check"]]))
        evidence = self.out(name) / record["check"]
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
        outside.write_text(fsm_witness_vcd(), encoding="utf-8")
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
        witness = fsm_witness_vcd()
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
        check = json.loads((self.out() / state_10["backends"]["informal"]["check"] / "check.json")
                           .read_text(encoding="utf-8"))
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

    def test_second_clock_in_parentheses(self) -> None:
        self.tree.edit_text("docs/example/fsm.sv", "@(posedge clk) begin", "@(posedge clk or negedge (en)) begin")
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(set(self.verdicts(docs).values()), {("UNSUPPORTED", "CLOCK_NOT_SUPPORTED")})
        self.assertEqual(self.launches(self.fork_log), [])

    def test_included_file(self) -> None:
        # The DUT is one self-contained file: an absolute include would work, unread and unrecorded by UNR.
        self.tree.edit_text("docs/example/fsm.sv", "endmodule", '  `include "/tmp/more.svh"\nendmodule')
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(set(self.verdicts(docs).values()), {("UNSUPPORTED", "SOURCE_NOT_SELF_CONTAINED")})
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
    """kirimasim inspect (P8 M1) finds a wrong formal.inputs before any search (exit 2, nothing written).

    Without inspect (a kirimasim before P8 M1), the witness and the replay still find it, point by point.
    """

    def check(self, inputs: list[dict], needle: str) -> None:
        self.set_formal(depth=3, inputs=inputs)
        self.assert_rejected(self.analyze(), 2, "formal.inputs", needle, out="analyze")
        self.assertEqual(self.launches(self.fork_log), [])
        self.sim_scenario(inspect_exit=2)
        docs = self.assert_analyzed(self.analyze(out="without-inspect"), 2, "without-inspect")
        self.assertEqual(self.verdicts(docs)["state_10"], ("MAPPING_ERROR", "FORMAL_INPUTS_MISMATCH"))
        self.assertEqual(docs["report"]["analysis"]["inspect"]["status"], "UNAVAILABLE")

    def test_input_left_out(self) -> None:
        self.check([], "en がない")

    def test_input_that_does_not_exist(self) -> None:
        self.check([{"name": "en", "width": 1}, {"name": "go", "width": 1}], "go は DUT の入力ではない")

    def test_width_two(self) -> None:
        # Multi-bit inputs are allowed from U1c; a width that differs from the DUT is a plan error.
        self.check([{"name": "en", "width": 2}], "en の幅が 2 で、DUT は 1")

    def test_width_zero(self) -> None:
        self.set_formal(depth=3, inputs=[{"name": "en", "width": 0}])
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

    def test_success_before_the_witness(self) -> None:
        # One more success at the witness's sample, but not the first: the cover held earlier than the checker says.
        self.check(successes_by_edges={"2": {"cp_10": 1}, "3": {"cp_10": 2}})

    def test_attempts(self) -> None:
        self.check(attempts_delta=1)

    def test_impossible_counts_with_a_difference_of_one(self) -> None:
        self.set_formal(depth=3)
        for cut, full in ((-1, 0), (3, 4)):
            with self.subTest(cut=cut, full=full):
                self.sim_scenario(successes_by_edges={"2": {"cp_10": cut}, "3": {"cp_10": full}})
                name = f"bad-count-{full}"
                docs = self.assert_analyzed(self.analyze(out=name), 3, name)
                self.assertEqual(self.verdicts(docs)["state_10"], ("ERROR", "REPLAY_FAILED"))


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


class Executables(AnalyzeCase):
    backends = ("informal", "native")

    def test_missing_fork(self) -> None:
        self.extra_env["FORK"] = ""
        self.assert_rejected(self.analyze(), 2, "FORK", out="analyze")
        self.assertEqual(self.launches(self.native_log), [])

    def test_missing_native(self) -> None:
        self.extra_env["NATIVE"] = str(self.base / "missing")
        self.assert_rejected(self.analyze(), 2, "NATIVE", out="analyze")
        self.assertEqual(self.launches(self.fork_log), [])

    def test_options_win_over_the_environment(self) -> None:
        self.extra_env.update(FORK="", NATIVE="")
        run = self.analyze("--informal", str(self.bin / "kirimasim-formal"),
                           "--native", str(self.bin / "kirimasim-formal-native"))
        self.assert_analyzed(run, 4)


class BothCheckers(AnalyzeCase):
    """B01-B04 and B08-B12 with both checkers (U1b)."""

    backends = ("informal", "native")

    def test_b01_depth_two(self) -> None:
        self.set_formal(depth=2)
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(set(self.verdicts(docs).values()), {("INCONCLUSIVE", "NOT_REACHED_WITHIN_DEPTH")})
        self.assertEqual(len(self.launches(self.fork_log)), 1)
        self.assertEqual(len(self.launches(self.native_log)), 1)

    def test_b02_both_witnesses_replay(self) -> None:
        self.set_formal(depth=3)
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs), {"state_10": REACHED["state_10"],
                                               "state_11": ("INCONCLUSIVE", "NOT_REACHED_WITHIN_DEPTH")})
        state_10 = docs["report"]["results"][0]
        for name in ("informal", "native"):
            self.assertEqual(state_10["backends"][name]["witness"], "REPLAYED", name)
        self.assertEqual(len(state_10["evidence"]), 4)
        self.assertNotIn("notices", state_10)
        state_11 = docs["report"]["results"][1]
        self.assertEqual({n: r["status"] for n, r in state_11["backends"].items()},
                         {"informal": "INCONCLUSIVE", "native": "NOT_REACHED"})
        native = json.loads((self.out() / state_10["backends"]["native"]["check"] / "check.json")
                            .read_text(encoding="utf-8"))
        self.assertEqual(native["witness"]["samples"][2], {"en": "0", "hi": "1", "lo": "0"})
        self.assertEqual(len(self.launches(self.sim_log)), 4)

    def test_b03_selected_only(self) -> None:
        self.set_formal(depth=3)
        self.tree.edit(PLAN, lambda doc: doc.update(targets=doc["targets"][:1]))
        docs = self.assert_analyzed(self.analyze(), 0)
        self.assertEqual(self.verdicts(docs), {"state_10": REACHED["state_10"]})

    def test_b04_already_hit(self) -> None:
        self.tree.use_mode("drive")
        self.tree.edit(PLAN, lambda doc: doc.update(targets=doc["targets"][:1]))
        self.extra_env.update(FORK="", NATIVE="")
        docs = self.assert_analyzed(self.analyze(), 0)
        self.assertEqual(self.verdicts(docs), {"state_10": ("NOT_RUN", "ALREADY_HIT")})
        self.assertEqual(self.launches(self.fork_log) + self.launches(self.native_log), [])

    def test_b08_both_inconsistent(self) -> None:
        self.set_formal(depth=4, assumptions=["as_on"])
        self.fork_scenario(report_patch={"status": "INCONSISTENT", "assumption_depth_raw": 2,
                                         "assumptions": ["as_on"]})
        self.native_scenario(report_patch={"status": "INCONSISTENT", "first_illegal": 3,
                                           "assumptions": ["as_on"]}, exit_code=2)
        docs = self.assert_analyzed(self.analyze(), 2)
        self.assertEqual(set(self.verdicts(docs).values()), {("INCONSISTENT", "LEGAL_PATHS_END")})
        state_10 = docs["report"]["results"][0]
        self.assertEqual({n: r["witness"] for n, r in state_10["backends"].items()},
                         {"informal": "REPLAYED", "native": "REPLAYED"})

    def test_b08_one_inconsistent(self) -> None:
        self.set_formal(depth=4, assumptions=["as_on"])
        self.fork_scenario(report_patch={"assumptions": ["as_on"]})
        self.native_scenario(report_patch={"status": "INCONSISTENT", "first_illegal": 3,
                                           "assumptions": ["as_on"]}, exit_code=2)
        docs = self.assert_analyzed(self.analyze(), 2)
        self.assertEqual(set(self.verdicts(docs).values()), {("INCONSISTENT", "LEGAL_PATHS_END")})

    def test_b08_inconsistent_with_a_failure(self) -> None:
        # OUT-02: the contradiction stays the verdict, and the other checker's failure is not lost.
        self.set_formal(depth=4, assumptions=["as_on"])
        self.fork_scenario(exit_code=3)
        self.native_scenario(report_patch={"status": "INCONSISTENT", "first_illegal": 3,
                                           "assumptions": ["as_on"]}, exit_code=2)
        run = self.analyze()
        docs = self.assert_analyzed(run, 3)
        self.assertEqual(set(self.verdicts(docs).values()), {("INCONSISTENT", "LEGAL_PATHS_END")})
        for row in docs["report"]["results"]:
            self.assertEqual(row["notices"],
                             [{"backend": "informal", "verdict": "ERROR", "reason": "BACKEND_FAILED"}])
        self.assertIn("state_10: informal は ERROR（BACKEND_FAILED）", run.stdout)

    def test_b08_witness_after_the_legal_paths(self) -> None:
        self.set_formal(depth=4)
        self.native_scenario(report_patch={"status": "INCONSISTENT", "first_illegal": 2}, exit_code=2)
        docs = self.assert_analyzed(self.analyze(), 3)
        # A witness at sample 2 when sample 2 has no legal path: the native report is broken.
        self.assertEqual(self.verdicts(docs)["state_11"], ("ERROR", "REPORT_INVALID"))
        self.assertEqual(docs["report"]["results"][0]["notices"][0]["reason"], "REPORT_INVALID")

    def test_b09_native_report(self) -> None:
        cases = {
            "first_illegal without INCONSISTENT": {"report_patch": {"first_illegal": 1}},
            "short trace": {"property_patch": {"cp_10": {"trace": [{"en": 1, "hi": 0, "lo": 0}]}}},
            "value two": {"property_patch": {"cp_10": {"trace": [{"en": 2, "hi": 0, "lo": 0}] * 3}}},
            "boolean value": {"property_patch": {"cp_10": {"trace": [{"en": True, "hi": 0, "lo": 0}] * 3}}},
            "fork vcd": {"property_patch": {"cp_10": {"vcd": "work/fsm.cp_10.vcd"}}},
            "fork status": {"property_patch": {"cp_11": {"status": "BOUNDED_SAFE"}}},
            "fork backend": {"report_patch": {"backend": "informal"}},
        }
        for number, (name, scenario) in enumerate(cases.items()):
            with self.subTest(name):
                self.set_formal(depth=3)
                self.native_scenario(**scenario)
                out = f"b09-{number}"
                docs = self.assert_analyzed(self.analyze(out=out), 3, out)
                self.assertEqual(self.verdicts(docs)["state_11"], ("ERROR", "REPORT_INVALID"))
                # The fork's valid witness still stands for state_10; the broken report raises the exit code.
                self.assertEqual(self.verdicts(docs)["state_10"], ("REACHABLE", "WITNESS_REPLAYED"))
                self.assertEqual(docs["report"]["results"][0]["notices"][0]["reason"], "REPORT_INVALID")

    def test_b10_assert_findings_from_both(self) -> None:
        self.tree.edit_text("docs/example/fsm.sv", "endmodule", ASSERT_LINE.lstrip() + "endmodule")
        self.tree.edit_text("docs/example/fsm.sv", "ap_never_10", "  ap_never_10")
        self.set_formal(depth=3)
        witness = fsm_witness_vcd()
        self.fork_scenario(
            extra_properties=[{"id": "ap_never_10", "kind": "assert", "status": "FAILED", "sample": 2,
                               "vcd": "work/fsm.ap_never_10.vcd"}],
            files={"work/fsm.ap_never_10.vcd": witness.replace("fsm.cp_10", "fsm.ap_never_10")})
        self.native_scenario(extra_properties=[{"id": "ap_never_10", "kind": "assert", "status": "FAILED",
                                                "sample": 2, "trace": [{"en": 1, "hi": 0, "lo": 0},
                                                                       {"en": 1, "hi": 0, "lo": 1},
                                                                       {"en": 0, "hi": 1, "lo": 0}]}])
        self.sim_scenario(assert_fail_line=14)
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs)["state_10"], REACHED["state_10"])
        findings = docs["report"]["analysis"]["findings"]
        self.assertEqual([(f["backend"], f["id"]) for f in findings],
                         [("informal", "ap_never_10"), ("native", "ap_never_10")])

    def test_b11_explicit_x(self) -> None:
        self.tree.edit_text("docs/example/fsm.sv", "hi <= !hi && lo;", "hi <= 1'bx;")
        self.set_formal(depth=3)
        self.native_scenario(reject=True)
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs)["state_10"], ("UNSUPPORTED", "FOUR_STATE_DIFFERENCE"))
        self.assertEqual(docs["report"]["analysis"]["backends"]["native"]["problem"]["reason"],
                         "BACKEND_REJECTED_INPUT")

    def test_b12_free_initial_state(self) -> None:
        self.tree.edit_text("docs/example/fsm.sv", "logic hi = 1'b0;", "logic hi;")
        self.tree.edit_text("docs/example/fsm.sv", "logic lo = 1'b0;", "logic lo;")
        self.set_formal(depth=3)
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs)["state_10"], ("INCONCLUSIVE", "WITNESS_NEEDS_INITIAL_STATE"))

    def test_b06_one_broken_witness(self) -> None:
        # The native witness replays, so the point is reachable; the broken fork output still fails the run.
        self.set_formal(depth=3)
        self.fork_scenario(vcd_replace=[["#10\n1!\n1%", "#10\n1!\n0%"]])
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(self.verdicts(docs)["state_10"], REACHED["state_10"])
        self.assertEqual(docs["report"]["results"][0]["notices"],
                         [{"backend": "informal", "verdict": "ERROR", "reason": "REPLAY_MISMATCH"}])

    def test_b06_both_broken(self) -> None:
        self.set_formal(depth=3)
        self.fork_scenario(remove=["work/fsm.cp_10.vcd"])
        self.native_scenario(property_patch={"cp_10": {"trace": [{"en": 1, "hi": 1, "lo": 1}] * 3}})
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(self.verdicts(docs)["state_10"][0], "ERROR")
        records = docs["report"]["results"][0]["backends"]
        self.assertEqual({n: r["witness"] for n, r in records.items()},
                         {"informal": "WITNESS_MISSING", "native": "REPLAY_MISMATCH"})

    def test_b13_input_left_out(self) -> None:
        B13FormalInputs.check(self, [], "en がない")  # type: ignore[arg-type]

    def test_b13_input_that_does_not_exist(self) -> None:
        B13FormalInputs.check(self, [{"name": "en", "width": 1}, {"name": "go", "width": 1}],  # type: ignore[arg-type]
                              "go は DUT の入力ではない")

    def test_b14_reach_time(self) -> None:
        self.set_formal(depth=3)
        self.sim_scenario(successes_by_edges={"2": {"cp_10": 1}})
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(self.verdicts(docs)["state_10"], ("ERROR", "REACH_TIME_MISMATCH"))

    def test_b15_baseline(self) -> None:
        docs = self.assert_analyzed(self.analyze("--rerun-baseline"), 4)
        self.assertEqual(docs["report"]["analysis"]["baseline"]["differences"], [])

    def test_b16_budgets(self) -> None:
        self.set_formal(depth=2, timeout_s=86400)
        docs = self.assert_analyzed(self.analyze(), 4)
        budgets = {n: b["internal_budget"] for n, b in docs["report"]["analysis"]["backends"].items()}
        self.assertEqual(budgets, {"informal": {"per_property_s": 3, "prove_total_s": 25},
                                   "native": {"per_query_s": 3}})


class B05Timeouts(AnalyzeCase):
    backends = ("informal", "native")

    def test_one_checker_times_out(self) -> None:
        self.set_formal(depth=3, timeout_s=1)
        self.fork_scenario(sleep=30)
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs), {"state_10": REACHED["state_10"],
                                               "state_11": ("INCONCLUSIVE", "NOT_REACHED_WITHIN_DEPTH")})
        state_10 = docs["report"]["results"][0]
        self.assertEqual(state_10["notices"], [{"backend": "informal", "verdict": "INCONCLUSIVE", "reason": "TIMEOUT"}])
        self.assertEqual(state_10["backends"]["native"]["witness"], "REPLAYED")
        self.assertTrue(docs["report"]["analysis"]["backends"]["informal"]["timed_out"])

    def test_both_time_out(self) -> None:
        self.set_formal(depth=3, timeout_s=1)
        self.fork_scenario(sleep=30)
        self.native_scenario(sleep=30)
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(set(self.verdicts(docs).values()), {("INCONCLUSIVE", "TIMEOUT")})


class B07Disagreement(AnalyzeCase):
    backends = ("informal", "native")

    def test_witness_against_a_complete_miss(self) -> None:
        self.set_formal(depth=3)
        self.native_scenario(property_patch={"cp_10": {"status": "NOT_REACHED", "sample": None, "trace": None}})
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(self.verdicts(docs)["state_10"], ("DISAGREEMENT", "WITNESS_AGAINST_BOUNDED_MISS"))
        state_10 = docs["report"]["results"][0]
        self.assertEqual(state_10["backends"]["informal"]["witness"], "REPLAYED")
        self.assertEqual(state_10["backends"]["native"]["status"], "NOT_REACHED")

    def test_unfinished_search_is_no_disagreement(self) -> None:
        self.set_formal(depth=3)
        self.native_scenario(property_patch={"cp_10": {"status": "INCONCLUSIVE", "sample": None, "trace": None}})
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs)["state_10"], REACHED["state_10"])
        self.assertNotIn("notices", docs["report"]["results"][0])

    def test_fork_miss_is_no_disagreement(self) -> None:
        # The fork's INCONCLUSIVE may be its internal budget, not a complete search (B16).
        self.set_formal(depth=3)
        self.fork_scenario(property_patch={"cp_10": {"status": "INCONCLUSIVE", "sample": None, "vcd": None}})
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs)["state_10"], REACHED["state_10"])

    def test_witness_that_does_not_replay_is_no_disagreement(self) -> None:
        self.set_formal(depth=3)
        self.native_scenario(property_patch={"cp_10": {"status": "NOT_REACHED", "sample": None, "trace": None}})
        self.fork_scenario(vcd_replace=[["#10\n1!\n1%", "#10\n1!\n0%"]])
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(self.verdicts(docs)["state_10"], ("ERROR", "REPLAY_MISMATCH"))


if __name__ == "__main__":
    unittest.main()
