"""Report the missing sampling evidence before attempting the per-bin search."""

import os
import unittest

import test_binsearch as example
import test_per_bin_hits as separate
from test_sample_lines import CALL, TB


@unittest.skipUnless(os.access(example.SIM, os.X_OK), "本体が必要です")
class SamplingEvidence(example.Measured):
    setup_guards = separate.PerBinHits.setup_guards
    analyze_bins = separate.PerBinHits.analyze_bins

    def diagnostic(self):
        run = example.SampleChecks.sweep(self, "diagnostic", "--per-bin-hits", "--depth", "0")
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertFalse(self.tree.path("diagnostic/trial-0000").exists())
        return run.stderr

    def test_missing_line_option(self):
        self.setup_guards("!q", lines=False)
        self.assertIn("--code-coverage=line", self.diagnostic())

    def test_scope_without_bench(self):
        self.setup_guards("!q")
        self.measure("--code-coverage=line", "--coverage-scope=tb.dut", "+edges=0")
        self.assertIn("測定範囲", self.diagnostic())

    def test_not_a_repeated_handle(self):
        self.measure("--code-coverage=line", "+edges=0")
        self.assertIn("同じインスタンスに複数", self.diagnostic())

    def test_unknown_else_selector_needs_a_known_value(self):
        self.tree.edit_text(TB, CALL, f"if (en) {CALL} else {CALL}")
        self.measure("--code-coverage=line", "+edges=0")
        self.assertRegex(self.diagnostic(), "inverse_.*call_1.*else")

    def test_missing_common_cross_site(self):
        self.setup_guards("q", first="!q", keys=("gated_low", "inverse_low", "pairs_low_low"))
        self.assertRegex(self.diagnostic(), "pairs_low_low.*同時")

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_disagreeing_calls_named_in_report_and_sweep(self):
        self.setup_guards("!q", keys=("inverse_high",))
        analysis, rows, _ = self.analyze_bins(4)
        self.assertEqual(analysis["backends"], {})
        self.assertEqual(rows["inverse_high"]["reason"], "SAMPLE_COUNT_UNCONFIRMED")
        message = analysis["baseline"]["bin_search"]["message"]
        self.assertEqual(rows["inverse_high"]["message"], message)
        self.assertRegex(message, "inverse_high.*call_0.*call_1.*増分")
        self.assertIn(message, self.diagnostic())
