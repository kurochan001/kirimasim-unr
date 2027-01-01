"""U5. Equal final bin counts can conceal mismatches on individual branches."""

import os
from pathlib import Path
import unittest

from kirimasim_unr import bincatalog, binsearch, replay
from kirimasim_unr.scan import prepare
import test_binsearch as example
from test_sample_lines import CALL, TB

SIM = Path(example.SIM).resolve()
PLAN = example.PLAN
SWAP = f"if (en) {CALL} else seen.sample(en, q, q);"


@unittest.skipUnless(os.access(example.SIM, os.X_OK), "本体が必要です")
class Events(example.Measured):
    def model(self, statement, terms, *, edges=0):
        self.tree.edit_text(TB, CALL, statement)
        self.tree.edit(PLAN, lambda doc: doc["bin_search"].update(conditions=terms, crosses={}))
        self.measure("--code-coverage=line,branch", "+stim=0100", f"+edges={edges}")
        prep = prepare(str(self.tree.path(PLAN)))
        catalog = bincatalog.check(SIM, prep, prep.plan.bin_search, self.tree.root)
        self.assertIn("paths", catalog["sampling"])
        selected = [p for p in prep.points if p.target.id in terms]
        return binsearch.build(prep, prep.dut.data.decode(), selected, sampling=catalog["sampling"])

    def trial(self, model, word):
        return binsearch.measure(model, SIM, word.ljust(4, "0"), len(word), self.tree.path("trial-" + word))

    def test_equal_totals_at_three_edges(self):
        model = self.model(SWAP, {"inverse_low": {"q": 1}, "inverse_high": {"q": 0}})
        # q before each edge is 0, 0, 1. The hint predicts high, high, low.
        # The actual samples are low, high, high. Both totals look correct.
        expected = [(1, 0), (1, 1), (1, 2)]
        for n, values in enumerate(expected, 1):
            counts, wave, record = self.trial(model, "010"[:n])
            self.assertEqual((counts["inverse_low"], counts["inverse_high"]), values)
        self.assertEqual(record["sample_lines"]["counts"], {"then": 1, "else": 2, "rise": 3, "fall": 3})
        with self.assertRaises(replay.Finding) as caught:
            binsearch.sample_counts(model, wave)
        self.assertEqual(caught.exception.reason, "REACH_TIME_MISMATCH")
        self.assertIn("else", caught.exception.message)
        self.assertIn("サンプル 0", caught.exception.message)

    def test_unknown_takes_else_even_for_negation(self):
        model = self.model(SWAP.replace("if (en)", "if (!en)"), {"inverse_high": {"q": 0}})
        for bit in ("x", "z"):
            counts, wave, _ = self.trial(model, bit)
            self.assertEqual(counts, {"inverse_high": 0})
            with self.assertRaises(replay.Finding) as caught:
                binsearch.sample_counts(model, wave, bit)
            self.assertIn("else", caught.exception.message)

    def test_skip_is_distinct_from_calling_an_unguarded_coverpoint(self):
        model = self.model(f"if (en) {CALL}", {"inverse_high": {"q": 0}})
        counts, wave, record = self.trial(model, "0")
        self.assertEqual(counts, {"inverse_high": 0})
        self.assertEqual(record["sample_lines"]["skipped"], 1)
        with self.assertRaises(replay.Finding) as caught:
            binsearch.sample_counts(model, wave)
        self.assertIn("inverse_high", caught.exception.message)

    def test_path_specific_guards_can_agree_on_every_visited_edge(self):
        model = self.model(f"if (en) {CALL} else seen.sample(en, !q, q);",
                           {"gated_low": {"en": 1, "q": 0}, "gated_high": {"en": 1, "q": 1}})
        for word in ("01xz", "0101", "1111", "0000"):
            counts, wave, _ = self.trial(model, word)
            self.assertEqual(binsearch.sample_counts(model, wave, word), (4, counts))

    def test_branch_guard_absent_from_the_hint_is_read_during_replay(self):
        model = self.model(SWAP, {"inverse_high": {"q": 0}})
        witness = replay.Witness(2, [("en", 1)], [{"en": b} for b in "010"], list(model.prep.plan.inputs))
        with self.assertRaises(replay.Finding) as caught:
            binsearch.check(model, "inverse_high", SIM, witness, self.tree.path("replay"))
        self.assertEqual(caught.exception.reason, "REACH_TIME_MISMATCH")
        self.assertIn("inverse_high", caught.exception.message)
        self.assertIn("else", caught.exception.message)

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_reject_baseline_when_opposite_errors_cancel(self):
        self.tree.edit_text(TB, "inverse: coverpoint b {", "inverse: coverpoint b { option.at_least = 3;")
        plan = self.tree.read(PLAN)
        for target in plan["targets"][2:4]:
            target["bin"]["at_least"] = 3
        self.tree.write(PLAN, plan)
        self.model(SWAP, {"inverse_low": {"q": 1}, "inverse_high": {"q": 0}}, edges=3)
        result = self.run_unr("analyze", PLAN, "--rerun-baseline", "--out", "out/scan")
        self.assert_rejected(result, 2, "基準再実行", "サンプル 0", "else", "inverse_")
