"""U5. Follow calls on different covergroup handles through a single branch."""

from copy import deepcopy
from dataclasses import replace
import json
import os
from pathlib import Path
import unittest

from kirimasim_unr import binsearch, replay
from kirimasim_unr.errors import InputError
from kirimasim_unr.scan import prepare
import test_binsearch as example
import test_sample_groups as groups

FIRST, SECOND = groups.FIRST, groups.SECOND
EITHER = f"if (en) {FIRST} else {SECOND}"
SIM = Path(example.SIM).resolve()


@unittest.skipUnless(os.access(example.SIM, os.X_OK), "本体が必要です")
class ConditionalGroups(example.Measured):
    setup_calls = groups.GroupCalls.setup_calls
    inspect = groups.GroupCalls.inspect

    def build(self, statement):
        self.setup_calls(statement)
        prep = prepare(str(self.tree.path(example.PLAN)))
        sample = self.inspect()
        self.assertNotIn("sequence", sample)
        self.assertEqual(sample["paths"]["pulse"]["status"], "CHECKED")
        return binsearch.build(prep, prep.dut.data.decode(), prep.points, sampling=sample)

    def trial(self, model, word):
        hits, wave, record = binsearch.measure(model, SIM, word.ljust(4, "0"), len(word),
                                               self.tree.path("run-" + word))
        return hits, wave, record["sample_lines"]

    def test_branch_sites_have_distinct_instances_and_counts(self):
        model = self.build(EITHER)
        split = model.sampling["paths"]
        self.assertEqual(split["if_true"], {"en": 1})
        self.assertEqual(split["common"], [])
        self.assertEqual([call["phase"] for call in split["calls"]], ["then", "else"])
        expected = [list(p.bin_row.ref.instance) for p in reversed(model.prep.points)]
        self.assertEqual([call["instance"] for call in split["calls"]], expected)
        hits, wave, lines = self.trial(model, "01xz")
        self.assertEqual(lines["counts"], {"rise": 4, "fall": 4, "call_0": 1, "call_1": 3})
        self.assertEqual((lines["calls"], lines["skipped"]), (4, 4))
        self.assertEqual(hits, {"other_high": 1, "gated_high": 0})
        self.assertEqual(binsearch.sample_counts(model, wave, "01xz"), (4, hits))

    def test_unconditional_before_optional_call(self):
        model = self.build(f"{FIRST} if (!en) {SECOND}")
        self.assertEqual(model.sampling["paths"]["common"], ["gated_high"])
        hits, wave, lines = self.trial(model, "0xz1")
        self.assertEqual(lines["counts"], {"rise": 4, "fall": 4, "call_0": 4, "call_1": 1})
        self.assertEqual((lines["calls"], lines["skipped"]), (5, 3))
        self.assertEqual(binsearch.sample_counts(model, wave), (4, hits))

    def test_unconditional_after_optional_call(self):
        model = self.build(f"if (en) {FIRST} {SECOND}")
        split = model.sampling["paths"]
        self.assertEqual([c["phase"] for c in split["calls"]], ["then", "after"])
        self.assertEqual(split["common"], ["other_high"])
        hits, wave, lines = self.trial(model, "0xz1")
        self.assertEqual(lines["counts"], {"rise": 4, "fall": 4, "call_0": 1, "call_1": 4})
        self.assertEqual(binsearch.sample_counts(model, wave), (4, hits))

    def test_four_handles_construction_plan_and_execution_orders_differ(self):
        self.tree.edit_text(groups.TB, "observations seen;", "observations seen, other, head, tail;")
        self.tree.edit_text(groups.TB, "seen = new;", "tail = new; other = new; head = new; seen = new;")
        self.tree.edit_text(groups.TB, FIRST, f"head.sample(en, q, !q); {EITHER} tail.sample(en, q, !q);")
        self.measure("--code-coverage=line,branch", "+edges=0")
        names = ("tail", "other", "head", "seen")
        rows = self.tree.read("runs/example-u5/once.json")["instances"]
        ids = {name: row["id"] for name, row in zip(names, rows, strict=True)}
        plan = self.tree.read(example.PLAN)
        high = plan["targets"][1]
        plan["targets"] = []
        terms = {}
        for name in ("seen", "head", "tail", "other"):
            target = deepcopy(high)
            target["id"] = name
            target["bin"]["instance"] = ids[name]
            plan["targets"].append(target)
            terms[name] = {"en": 0, "q": 0} if name == "other" else {"en": 1, "q": 1}
        plan["bin_search"].update(conditions=terms, crosses={})
        self.tree.write(example.PLAN, plan)
        prep = prepare(str(self.tree.path(example.PLAN)))
        sample = self.inspect()
        calls = sample["paths"]["calls"]
        self.assertEqual([c["instance"] for c in calls], [ids[n] for n in ("head", "seen", "other", "tail")])
        self.assertEqual([c["phase"] for c in calls], ["before", "then", "else", "after"])
        model = binsearch.build(prep, prep.dut.data.decode(), prep.points, sampling=sample)
        hits, wave, lines = self.trial(model, "1110")
        self.assertEqual(lines["counts"], {"rise": 4, "fall": 4, "call_0": 4, "call_1": 3,
                                            "call_2": 1, "call_3": 4})
        self.assertEqual((lines["calls"], lines["skipped"]), (12, 4))
        self.assertEqual(binsearch.sample_counts(model, wave, "1110"), (4, hits))

    def test_no_call_on_one_path_and_two_on_the_other(self):
        model = self.build(f"if (en) begin {FIRST} {SECOND} end")
        _, wave, lines = self.trial(model, "0xz1")
        self.assertEqual(lines["counts"], {"rise": 4, "fall": 4, "call_0": 1, "call_1": 1})
        self.assertEqual((lines["calls"], lines["skipped"]), (2, 6))
        # The hint expects other_high on 0, but the else path makes no call.
        with self.assertRaises(replay.Finding) as caught:
            binsearch.sample_counts(model, wave)
        self.assertIn("other_high", caught.exception.message)
        self.assertIn("else", caught.exception.message)

    def test_swapping_counts_preserves_total_but_fails_per_site(self):
        model = self.build(EITHER)
        _, wave, _ = self.trial(model, "1110")
        sites = model.line_sites
        counts = {tuple(sites[key]["source"]): n for key, n in
                  (("rise", 4), ("fall", 4), ("call_0", 1), ("call_1", 3))}
        measured = model.prep.coverage
        code = tuple(replace(p, count=counts[p.source]) if p.kind == "line" and p.source in counts
                     else p for p in measured.code)
        with self.assertRaises(replay.Finding) as caught:
            binsearch.check_sample_lines(model, replace(measured, code=code), wave)
        self.assertIn("call_0", caught.exception.message)

    def test_wrong_unconditional_guard_is_rejected_even_without_edges(self):
        self.setup_calls(f"if (en) {FIRST} {SECOND}")
        self.tree.edit(example.PLAN, lambda d: d["bin_search"]["conditions"]["other_high"].update(en=1))
        with self.assertRaisesRegex(InputError, "other_high.*採取条件"):
            self.inspect()

    def test_delay_in_one_arm(self):
        self.setup_calls(f"if (en) {FIRST} else #1 {SECOND}")
        self.assertNotIn("paths", self.inspect())

    def test_write_between_guard_and_sample(self):
        self.setup_calls(f"if (en) begin en = !en; {FIRST} end else {SECOND}")
        self.assertNotIn("paths", self.inspect())

    def test_no_confirmation_for_a_second_branch(self):
        self.setup_calls(f"if (en) {FIRST} if (!en) {SECOND}")
        self.assertNotIn("paths", self.inspect())

    def test_without_line_coverage_only_the_structure_is_checked(self):
        self.setup_calls(EITHER, lines=False)
        sample = self.inspect()
        self.assertIn("paths", sample)
        self.assertNotIn("line_sites", sample)

    def add_cross(self):
        _, second = self.setup_calls(EITHER)
        plan = self.tree.read(example.PLAN)
        inverse, cross = (deepcopy(self.original_targets[i]) for i in (2, 6))
        for target in (inverse, cross):
            target["bin"]["instance"] = second
        plan["targets"].extend((inverse, cross))
        plan["bin_search"]["conditions"]["inverse_low"] = {"en": 0, "q": 0}
        plan["bin_search"]["crosses"] = {"pairs_high_low": ["other_high", "inverse_low"]}
        self.tree.write(example.PLAN, plan)

    def test_else_is_not_a_binary_zero_for_the_second_instance(self):
        self.add_cross()
        prep = prepare(str(self.tree.path(example.PLAN)))
        model = binsearch.build(prep, prep.dut.data.decode(), prep.points, sampling=self.inspect())
        for bit in ("x", "z"):
            hits, wave, lines = self.trial(model, bit)
            self.assertEqual((lines["counts"]["call_0"], lines["counts"]["call_1"]), (0, 1))
            self.assertEqual((hits["inverse_low"], hits["pairs_high_low"]), (1, 0))
            with self.assertRaises(replay.Finding) as caught:
                binsearch.sample_counts(model, wave, bit)
            self.assertIn("inverse_low", caught.exception.message)
            self.assertIn("else", caught.exception.message)

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_both_checkers_replay_the_selected_instance_and_its_cross(self):
        self.add_cross()
        run = self.run_unr("analyze", example.PLAN, "--rerun-baseline", "--out", "out/scan")
        self.assertEqual(run.code, 0, run.stdout + run.stderr)
        docs = self.documents()
        self.assertEqual(docs["review"]["candidates"], [])
        rows = self.by_id(docs)[0]
        for key, sample in (("other_high", 1), ("gated_high", 3), ("pairs_high_low", 0)):
            for engine in ("informal", "native"):
                info = rows[key]["backends"][engine]
                self.assertEqual((info["sample"], info["witness"]), (sample, "REPLAYED"))
                check = json.loads((self.out() / info["check"] / "check.json").read_bytes())
                for prefix in check["replays"]:
                    n = prefix["edges"]
                    bits = check["stimulus"][:n]
                    self.assertEqual(prefix["sample_lines"]["counts"],
                                     {"rise": n, "fall": n, "call_0": bits.count("1"), "call_1": bits.count("0")})
