"""U5. Two handles of one type can see different values at the same edge."""

from copy import deepcopy
import json
import os
from pathlib import Path
import unittest

from kirimasim_unr import bincatalog
from kirimasim_unr.errors import InputError
from kirimasim_unr.scan import prepare
import test_binsearch as example

TB = "docs/example-u5/tb.sv"
FIRST = "seen.sample(en, q, !q);"
SECOND = "other.sample(!en, !q, q);"


@unittest.skipUnless(os.access(example.SIM, os.X_OK), "本体が必要です")
class GroupCalls(example.Measured):
    def setup_calls(self, statement, *, lines=True):
        self.tree.edit_text(TB, "observations seen;", "observations seen, other;")
        self.tree.edit_text(TB, "seen = new;", "seen = new; other = new;")
        self.tree.edit_text(TB, FIRST, statement)
        self.measure("+edges=0", *(["--code-coverage=line,branch"] if lines else []))
        first, second = self.tree.read("runs/example-u5/once.json")["instances"]
        self.assertEqual(first["type"], second["type"])
        self.assertNotEqual(first["id"], second["id"])
        plan = self.tree.read(example.PLAN)
        self.original_targets = plan["targets"]
        high = plan["targets"][1]
        other = deepcopy(high)
        other["id"] = "other_high"
        other["bin"]["instance"] = second["id"]
        # Reverse the plan order. The position and the bin label alone are identical.
        plan["targets"] = [other, high]
        plan["bin_search"].update(conditions={"other_high": {"en": 0, "q": 0},
                                              "gated_high": {"en": 1, "q": 1}}, crosses={})
        self.tree.write(example.PLAN, plan)
        return first["id"], second["id"]

    def inspect(self):
        prep = prepare(str(self.tree.path(example.PLAN)))
        catalog = bincatalog.check(Path(example.SIM), prep, prep.plan.bin_search, self.tree.root)
        self.assertEqual(catalog["status"], "CHECKED", catalog)
        return catalog["sampling"]

    def test_order_comes_from_control_flow(self):
        first, second = self.setup_calls(FIRST + " " + SECOND)
        sample = self.inspect()
        sequence = sample["sequence"]
        self.assertEqual(sequence["status"], "CHECKED")
        self.assertEqual(sequence["pulse"]["status"], "CHECKED")
        self.assertEqual([call["instance"] for call in sequence["calls"]], [first, second])
        self.assertEqual([call["conditions"] for call in sequence["calls"]],
                         [{"gated_high": {"en": 1, "q": 1}}, {"other_high": {"en": 0, "q": 0}}])
        self.assertEqual(set(sample["line_sites"]), {"call_0", "call_1", "rise", "fall"})

    def test_reversed_calls_without_line_coverage(self):
        first, second = self.setup_calls(SECOND + " " + FIRST, lines=False)
        sample = self.inspect()
        self.assertEqual([call["instance"] for call in sample["sequence"]["calls"]], [second, first])
        self.assertNotIn("line_sites", sample)

    def test_mismatched_second_guard_is_detected_with_no_edges(self):
        self.setup_calls(FIRST + " " + SECOND)
        self.tree.edit(example.PLAN, lambda doc: doc["bin_search"]["conditions"]["other_high"].update(en=1))
        with self.assertRaisesRegex(InputError, "other_high.*採取条件"):
            self.inspect()

    def test_multiple_calls_on_the_same_handle(self):
        self.setup_calls(FIRST + " " + SECOND + " " + FIRST)
        self.assertNotIn("sequence", self.inspect())

    def test_intervening_write(self):
        self.setup_calls(FIRST + " en = !en; " + SECOND)
        self.assertNotIn("sequence", self.inspect())

    def test_intervening_delay(self):
        self.setup_calls(FIRST + " #1 " + SECOND)
        self.assertNotIn("sequence", self.inspect())

    def test_bypass_of_second_call(self):
        self.setup_calls(FIRST + " if (en) " + SECOND)
        self.assertNotIn("sequence", self.inspect())

    def test_four_state_sweep_tracks_both_calls(self):
        self.setup_calls(FIRST + " " + SECOND)
        result = example.SampleChecks.sweep(self, "all", "--four-state", "--depth", "2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        totals = self.tree.read("all/summary.json")["sample_lines"]
        self.assertEqual(totals, {"trials": 21, "edges": 36, "calls": 72, "skipped": 0})

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_cross_uses_only_members_of_the_second_group(self):
        first, second = self.setup_calls(FIRST + " " + SECOND)
        doc = self.tree.read(example.PLAN)
        inverse, pair = (deepcopy(self.original_targets[i]) for i in (2, 6))
        for row in (inverse, pair):
            row["bin"]["instance"] = second
        doc["targets"].extend((inverse, pair))
        doc["bin_search"]["conditions"]["inverse_low"] = {"q": 0}
        doc["bin_search"]["crosses"] = {"pairs_high_low": ["other_high", "inverse_low"]}
        self.tree.write(example.PLAN, doc)
        run = self.run_unr("analyze", example.PLAN, "--rerun-baseline", "--out", "out/scan")
        self.assertEqual(run.code, 0, run.stdout + run.stderr)
        docs = self.documents()
        self.assertEqual(docs["review"]["candidates"], [])
        rows = self.by_id(docs)[0]
        for name in ("native", "informal"):
            self.assertEqual(rows["pairs_high_low"]["backends"][name]["sample"], 0)
            self.assertEqual(rows["other_high"]["backends"][name]["sample"], 1)
        inverse["bin"]["instance"] = first
        self.tree.write(example.PLAN, doc)
        self.assert_rejected(self.run_unr("analyze", example.PLAN, "--out", "out/mixed"),
                             2, "cross", out="mixed")

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_replay_each_threshold_on_its_own_handle(self):
        self.setup_calls(SECOND + " " + FIRST)
        run = self.run_unr("analyze", example.PLAN, "--rerun-baseline", "--out", "out/scan")
        self.assertEqual(run.code, 0, run.stdout + run.stderr)
        docs = self.documents()
        self.assertEqual(docs["review"]["candidates"], [])
        results = self.by_id(docs)[0]
        for key, sample in (("other_high", 1), ("gated_high", 3)):
            row = results[key]
            self.assertEqual(row["verdict"], "REACHABLE")
            for engine in ("native", "informal"):
                record = row["backends"][engine]
                self.assertEqual((record["sample"], record["witness"]), (sample, "REPLAYED"))
                check = json.loads((self.out() / record["check"] / "check.json").read_bytes())
                self.assertEqual([run["hits"][key] for run in check["replays"]], [1, 2])
                for run in check["replays"]:
                    self.assertEqual(run["sample_lines"]["counts"],
                                     dict.fromkeys(("call_0", "call_1", "rise", "fall"), run["edges"]))
