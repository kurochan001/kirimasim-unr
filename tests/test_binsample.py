"""U5. Compare zero-edge hints against the actual elaborated sample, independently of hits."""

import os
from pathlib import Path
import unittest

from kirimasim_unr import bincatalog
from kirimasim_unr.scan import prepare
import test_binsearch as example

TB = "docs/example-u5/tb.sv"
PLAN = example.PLAN


@unittest.skipUnless(os.access(example.SIM, os.X_OK), "未実施: KIRIMASIM が必要です")
class ClockDriver(example.Measured):
    def inspect(self, old, new):
        self.tree.edit_text(TB, old, new)
        self.measure("+edges=0")
        prep = prepare(str(self.tree.path(PLAN)))
        catalog = bincatalog.check(Path(example.SIM).resolve(), prep, prep.plan.bin_search, self.tree.root)
        self.assertEqual(catalog["status"], "CHECKED", catalog)
        return catalog["sampling"]

    def test_different_high_and_low_durations(self):
        match = self.inspect("#5 clk = 0;", "#7 clk = 0;")
        self.assertEqual(match["pulse"], {"status": "CHECKED", "initial_low": [0, 2, 9],
                                          "before_ticks": 5, "high_ticks": 7, "low_write": [0, 34, 10]})

    def test_writing_one_to_a_clock_that_starts_high_is_not_a_rising_edge(self):
        match = self.inspect("logic clk = 0", "logic clk = 1")
        self.assertEqual(match["status"], "CHECKED")
        self.assertEqual(match["pulse"]["status"], "UNAVAILABLE")

    def test_an_extra_clock_pulse_outside_the_sample_site(self):
        match = self.inspect("edges = 4;", "clk = 1; #1 clk = 0; edges = 4;")
        self.assertEqual(match["pulse"]["status"], "UNAVAILABLE")

    def test_zero_delay_after_sampling(self):
        match = self.inspect("#5 clk = 0;", "#0 clk = 0;")
        self.assertEqual(match["pulse"]["status"], "UNAVAILABLE")

    def test_a_path_bypassing_the_call_is_not_one_sample_per_edge(self):
        match = self.inspect("seen.sample(en,", "if (en) seen.sample(en,")
        self.assertEqual(match.get("pulse", match)["status"], "UNAVAILABLE")


@unittest.skipUnless(os.access(example.SIM, os.X_OK), "未実施: KIRIMASIM が必要です")
class SampleSweep(example.Measured):
    sweep = example.SampleChecks.sweep

    def setUp(self):
        super().setUp()
        self.measure("+edges=0")
        self.tree.edit(PLAN, lambda d: d["bin_search"].update(conditions={"gated_low": {"q": 0}}, crosses={}))

    def test_an_empty_trace_does_not_overrule_a_known_mismatch(self):
        run = self.sweep("short", "--depth", "0")
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn("gated_low", run.stderr)
        summary = self.tree.read("short/summary.json")
        self.assertEqual(summary["catalog"]["status"], "MISMATCH")
        self.assertEqual(summary["trials"], 1)
        self.assertNotIn("failure", summary)

    def test_missing_guard_also_reports_the_first_failing_input(self):
        run = self.sweep("mismatch")
        self.assertEqual(run.returncode, 1, run.stderr)
        summary = self.tree.read("mismatch/summary.json")
        self.assertEqual(summary["catalog"]["status"], "MISMATCH")
        failure = summary["failure"]
        self.assertEqual((failure["edges"], failure["stimulus"]), (1, "0000"))
        self.assertEqual(failure["measured"], {"gated_low": 0})
        self.assertEqual(failure["predicted"], {"gated_low": 1})

    def test_a_single_bin_without_any_cross_can_be_checked(self):
        self.tree.edit(PLAN, lambda d: d["bin_search"]["conditions"]["gated_low"].update(en=1))
        run = self.sweep("single", "--depth", "1")
        self.assertEqual(run.returncode, 0, run.stderr)
        catalog = self.tree.read("single/summary.json")["catalog"]
        self.assertEqual(catalog["crosses"], {})
        self.assertEqual(catalog["sampling"]["conditions"], {"gated_low": {"q": 0, "en": 1}})


@unittest.skipUnless(example.TOOLS, "未実施: KIRIMASIM・FORK・NATIVE が必要です")
class SampleSite(example.Measured):
    def run_checked(self, output, code=4):
        run = self.run_unr("analyze", PLAN, "--rerun-baseline", "--out", "out/" + output)
        self.assertEqual(run.code, code, run.stdout + run.stderr)
        docs = self.documents(output)
        self.assertEqual(docs["review"]["candidates"], [])
        summary = docs["report"]["analysis"]["baseline"]["bin_search"]
        self.assertEqual(summary["edges"], 0)
        self.assertFalse(any(summary["hits"].values()))
        self.assertEqual(summary["catalog"]["status"], "CHECKED")
        return summary["catalog"]["sampling"], self.by_id(docs)[0]

    def reject(self, key, change=None):
        self.measure("+edges=0")
        if change:
            self.tree.edit(PLAN, lambda d: change(d["bin_search"]["conditions"]))
        run = self.run_unr("analyze", PLAN, "--rerun-baseline", "--out", "out/bad")
        self.assert_rejected(run, 2, key, "採取条件", out="bad")

    def test_no_edges_still_checks_guard_and_polarity(self):
        self.measure("+edges=0")
        match, rows = self.run_checked("empty")
        self.assertEqual(match["status"], "CHECKED", match)
        self.assertEqual(match["conditions"], self.tree.read(PLAN)["bin_search"]["conditions"])
        self.assertEqual(match["sample"], [0, 32, 7])
        self.assertEqual(match["clock_write"], [0, 33, 7])
        self.assertEqual(match["pulse"]["status"], "CHECKED")
        self.assertEqual(rows["gated_high"]["reason"], "WITNESS_REPLAYED")

    def test_no_cross_still_checks_the_sampling_guard(self):
        self.tree.edit(PLAN, lambda d: d["bin_search"].update(conditions={"gated_low": {"q": 0, "en": 1}},
                                                            crosses={}))
        self.reject("gated_low", lambda terms: terms["gated_low"].pop("en"))

    def test_inverted_port_cannot_be_treated_as_a_copy(self):
        self.reject("inverse_high", lambda terms: terms["inverse_high"].update(q=1))

    def test_inverted_enable_is_taken_from_the_bench(self):
        self.tree.edit_text(TB, "seen.sample(en,", "seen.sample(!en,")
        self.reject("gated_low")

    def vector(self, expression):
        dut = "docs/example-u5/pulse.sv"
        self.tree.edit_text(dut, "clk, en,", "clk, input logic [0:1] cmd,")
        self.tree.edit_text(dut, "if (en)", "if (cmd == 2'd2)")
        self.tree.edit_text(TB, "0, en, q;", "0, q; logic [0:1] cmd;")
        self.tree.edit_text(TB, "logic [3:0]", "logic [7:0]")
        self.tree.edit_text(TB, "en = stimulus[3-i];", "cmd = stimulus[7-2*i -: 2];")
        self.tree.edit_text(TB, "seen.sample(en,", f"seen.sample({expression},")

        def update(d):
            d["formal"].update(inputs=[{"name": "cmd", "width": 2}])
            spec = d["bin_search"]
            spec["stimulus_width"] = 8
            spec["conditions"].update(gated_low={"cmd": 2, "q": 0}, gated_high={"cmd": 2, "q": 1})

        self.tree.edit(PLAN, update)

    @unittest.skipUnless(os.environ.get("NATIVE_VECTORS"), "未実施: NATIVE_VECTORS が必要です")
    def test_ascending_vector_compares_the_whole_word(self):
        self.extra_env = {"NATIVE": os.environ["NATIVE_VECTORS"]}
        self.vector("2'b10 == cmd")
        self.measure("+edges=0")
        match, rows = self.run_checked("vector")
        self.assertEqual(match["status"], "CHECKED", match)
        self.assertEqual(match["conditions"]["gated_low"], {"cmd": 2, "q": 0})
        self.assertEqual(rows["gated_high"]["bin_replay"]["stimulus"], "10101010")

    def test_ascending_vector_cannot_swap_the_two_bits(self):
        self.vector("cmd == 2'b10")
        self.reject("gated_high", lambda terms: terms["gated_high"].update(cmd=1))

    def test_renamed_ports_do_not_require_matching_bench_names(self):
        self.tree.edit_text(TB, "pulse dut(.*);", "pulse dut(.clk(tick), .en(req), .q(ack));")
        self.tree.edit_text(TB, "logic clk = 0, en, q;", "logic tick = 0, req, ack;")
        for old, new in (("en = stimulus", "req = stimulus"), ("clk = 1;", "tick = 1;"),
                         ("#5 clk = 0;", "#5 tick = 0;"), ("sample(en, q, !q)", "sample(req, ack, !ack)")):
            self.tree.edit_text(TB, old, new)
        self.measure("+edges=0")
        match, _ = self.run_checked("renamed")
        self.assertEqual(match["status"], "CHECKED", match)
        self.assertEqual(match["conditions"]["gated_high"], {"en": 1, "q": 1})

    def test_clock_write_before_sample_gives_no_static_confirmation(self):
        self.tree.edit_text(TB, "seen.sample(en, q, !q);\n      clk = 1;",
                            "clk = 1;\n      #1 seen.sample(en, q, !q);")
        self.measure("+edges=0")
        match, rows = self.run_checked("late", 3)
        self.assertEqual(match["status"], "UNAVAILABLE")
        self.assertNotIn("conditions", match)
        self.assertEqual(rows["gated_low"]["reason"], "REACH_TIME_MISMATCH")

    def test_multiple_sites_fall_back_to_measured_replay(self):
        self.tree.edit_text(TB, "seen.sample(en, q, !q);",
                            "if (en) seen.sample(en, q, !q); else seen.sample(en, q, !q);")
        self.measure("+edges=0")
        match, rows = self.run_checked("sites")
        self.assertEqual(match["status"], "UNAVAILABLE")
        self.assertEqual(rows["gated_low"]["reason"], "WITNESS_REPLAYED")
