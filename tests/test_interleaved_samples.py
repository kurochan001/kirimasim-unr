"""Check repeated calls to different instances of one covergroup type."""

from copy import deepcopy
import json
import os
from pathlib import Path
import unittest

from kirimasim_unr import binsearch
from kirimasim_unr.errors import InputError
import test_binsearch as example
import test_per_bin_hits as separate
import test_sample_groups as groups
from test_sample_groups import FIRST, SECOND

SIM = Path(example.SIM).resolve()


@unittest.skipUnless(os.access(example.SIM, os.X_OK), "本体が必要です")
class Interleaved(example.Measured):
    setup_calls = groups.GroupCalls.setup_calls
    model = separate.PerBinHits.model
    analyze_bins = separate.PerBinHits.analyze_bins

    def test_same_coordinates_different_constructors(self):
        left, right = self.setup_calls(f"{FIRST} {SECOND} {FIRST}")
        model = self.model()
        repeated = model.sampling["repeated"]
        self.assertEqual([c["instance"] for c in repeated["calls"]], [left, right, left])
        self.assertEqual(repeated["matching_calls_by_bin"], {"gated_high": [0, 2], "other_high": [1]})
        hits, wave, execution = binsearch.measure(model, SIM, "0x11", 4, self.tree.path("trial"))
        self.assertEqual(hits, {"gated_high": 2, "other_high": 1})
        self.assertEqual(binsearch.sample_counts(model, wave, "0x11"), (4, hits))
        self.assertEqual(execution["sample_lines"]["calls"], 12)

    def test_overlapping_guards_and_skipped_sites(self):
        self.setup_calls(f"if (!en) {SECOND} {FIRST} if (en) {FIRST} if (!q) {SECOND}")
        model = self.model()
        self.assertEqual(model.sampling["repeated"]["matching_calls_by_bin"],
                         {"gated_high": [1, 2], "other_high": [0, 3]})
        hits, wave, execution = binsearch.measure(model, SIM, "0z11", 4, self.tree.path("trial"))
        self.assertEqual(hits, {"gated_high": 2, "other_high": 2})
        self.assertEqual(binsearch.sample_counts(model, wave, "0z11"), (4, hits))
        self.assertEqual(execution["sample_lines"]["counts"],
                         {"call_0": 1, "call_1": 4, "call_2": 2, "call_3": 3, "rise": 4, "fall": 4})
        self.assertEqual(execution["sample_lines"]["skipped"], 6)

    def test_hint_from_the_other_instance_fails_even_at_zero_edges(self):
        self.setup_calls(f"{SECOND} {FIRST} {SECOND}")
        self.tree.edit(example.PLAN, lambda doc: doc["bin_search"]["conditions"]["other_high"].update(en=1, q=1))
        with self.assertRaisesRegex(InputError, "other_high.*値の違い"):
            self.model()

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_crosses_on_two_instances_keep_separate_prefixes(self):
        left, right = self.setup_calls(f"{SECOND} {FIRST} {SECOND}")
        plan = self.tree.read(example.PLAN)
        for group, prefix, high, q in ((left, "left", "gated_high", 1), (right, "right", "other_high", 0)):
            inverse = deepcopy(self.original_targets[2])
            cross = deepcopy(self.original_targets[6])
            for item in (inverse, cross):
                item["bin"]["instance"] = group
                item["id"] = prefix + "_" + item["id"]
                plan["targets"].append(item)
            plan["bin_search"]["conditions"][inverse["id"]] = {"q": q}
            plan["bin_search"]["crosses"][cross["id"]] = [high, inverse["id"]]
        self.tree.write(example.PLAN, plan)
        analysis, rows, _ = self.analyze_bins()
        steps = analysis["bin_search"]["hits_per_match_by_bin"]
        for key, sample, step in (("gated_high", 3, 1), ("other_high", 0, 2),
                                  ("left_pairs_high_low", 1, 1), ("right_pairs_high_low", 0, 2)):
            self.assertEqual(steps[key], step)
            for engine in ("native", "informal"):
                info = rows[key]["backends"][engine]
                self.assertEqual((info["sample"], info["witness"]), (sample, "REPLAYED"))
                check = json.loads((self.out() / info["check"] / "check.json").read_bytes())
                self.assertEqual(check["reach_time"]["through"] - check["reach_time"]["before"], step)

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_delay_after_a_different_handle_withholds_both(self):
        self.setup_calls(f"{FIRST} {SECOND} #1 {FIRST}")
        analysis, rows, _ = self.analyze_bins(4)
        self.assertEqual(analysis["backends"], {})
        self.assertEqual({r["reason"] for r in rows.values()}, {"SAMPLE_COUNT_UNCONFIRMED"})
