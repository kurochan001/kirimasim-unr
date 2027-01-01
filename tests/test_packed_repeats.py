"""U5. A packed command can sample several times while a second input holds state."""

import json
import os
from pathlib import Path
import unittest

from kirimasim_unr import binsearch
import test_binsearch as example
import test_per_bin_hits as separate
from test_sample_lines import CALL, TB


@unittest.skipUnless(os.access(example.SIM, os.X_OK), "本体が必要です")
class PackedRepeats(example.Measured):
    model = separate.PerBinHits.model
    analyze_bins = separate.PerBinHits.analyze_bins

    def setUp(self):
        super().setUp()
        dut = "docs/example-u5/pulse.sv"
        self.tree.edit_text(dut, "clk, en,", "clk, input logic [0:1] cmd, input logic advance,")
        self.tree.edit_text(dut, "if (en)", "if (advance && cmd == 2'b10)")
        self.tree.edit_text(TB, "0, en, q;", "0, q, advance; logic [0:1] cmd;")
        self.tree.edit_text(TB, "logic [3:0] stimulus;", "logic [8:0] stimulus;")
        self.tree.edit_text(TB, "edges = 4;", "edges = 3;")
        self.tree.edit_text(TB, "edges > 4", "edges > 3")
        self.tree.edit_text(TB, "0 to 4 edges", "0 to 3 edges")
        self.tree.edit_text(TB, "en = stimulus[3-i];", "{cmd, advance} = stimulus[8-3*i -: 3];")
        self.tree.edit_text(TB, "inverse: coverpoint b {", "inverse: coverpoint b iff (enable) {")
        self.tree.edit_text(TB, "option.at_least = 2;", "option.at_least = 5;")
        call = "seen.sample(cmd == 2'b10, q, !q);"
        self.tree.edit_text(TB, CALL, f"if (q) {call} else begin {call} {call} end if (cmd == 2'b10) {call} {call}")
        plan = self.tree.read(example.PLAN)
        plan["formal"].update(depth=3, inputs=[{"name": "cmd", "width": 2}, {"name": "advance", "width": 1}])
        plan["bin_search"]["stimulus_width"] = 9
        for terms in plan["bin_search"]["conditions"].values():
            terms.pop("en", None)
            terms["cmd"] = 2
        for target in plan["targets"]:
            if target["id"] in separate.KEYS:
                target["bin"]["at_least"] = 5
        self.tree.write(example.PLAN, plan)
        self.measure("--code-coverage=line,branch", "+edges=0")

    def test_unknown_command_and_unknown_advance_have_different_effects(self):
        model = self.model()
        # A command of 1x still executes three calls with no hits. A
        # command of 10 with advance X or Z hits while the state holds.
        for bits, low, high, calls in (("1xz101100", 4, 3, [1, 2, 2, 2, 3]),
                                       ("10x10z101", 12, 0, [0, 3, 3, 3, 3])):
            hits, wave, record = binsearch.measure(model, Path(example.SIM).resolve(), bits, 3, self.tree.path(bits))
            expected = {"gated_low": low, "gated_high": high, "inverse_low": high, "inverse_high": low,
                        "pairs_low_low": 0, "pairs_low_high": low, "pairs_high_low": high, "pairs_high_high": 0}
            self.assertEqual(hits, expected)
            self.assertEqual(binsearch.sample_counts(model, wave, bits), (3, expected))
            self.assertEqual([record["sample_lines"]["counts"][f"call_{i}"] for i in range(5)], calls)
            self.assertEqual(record["sample_lines"]["skipped"], 15 - sum(calls))

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_holding_the_state_reaches_five_hits_before_toggling_again(self):
        analysis, rows, _ = self.analyze_bins(4)
        self.assertFalse(analysis["bin_search"]["proof"])
        for key in ("pairs_low_low", "pairs_high_high"):
            self.assertEqual(rows[key]["verdict"], "INCONCLUSIVE")
        for key, step, sample in (("gated_low", 4, 1), ("gated_high", 3, 2)):
            for engine in ("native", "informal"):
                info = rows[key]["backends"][engine]
                self.assertEqual((info["sample"], info["witness"]), (sample, "REPLAYED"))
                check = json.loads((self.out() / info["check"] / "check.json").read_bytes())
                self.assertEqual(check["reach_time"], {"before": step, "through": 2 * step, "at_least": 5})
