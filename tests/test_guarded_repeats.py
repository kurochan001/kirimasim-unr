"""U5. A repeated handle can have a fixed hit increment despite two guards."""

from dataclasses import replace
from itertools import product
import json
import os
from pathlib import Path
import unittest

from kirimasim_unr import binsample, binsearch, replay
from kirimasim_unr.errors import InputError
from kirimasim_unr.modelgap import Unreadable
from kirimasim_unr.scan import prepare
import test_binsearch as example
import test_repeated_samples as repeated
from test_sample_lines import CALL, TB

PLAN = example.PLAN
SIM = Path(example.SIM).resolve()


class MatchingSites(unittest.TestCase):
    def test_each_accepted_conjunction_matches_the_exact_sites_in_four_states(self):
        selectors = [{"en": 0}, {"en": 1}, {"q": 0}, {"q": 1}]
        bins = selectors + [{"en": en, "q": q} for en, q in product((0, 1), repeat=2)]
        increments = set()
        for first, second, terms in product(selectors, selectors, bins):
            calls = [{"if_true": guard, "conditions": {"target": terms}} for guard in (first, second)]
            try:
                sites, predicates = binsample._matching_sites(calls)
            except Unreadable:
                continue
            increments.add(len(sites))
            for en, q in product((0, 1, "x", "z"), repeat=2):
                values = {"en": en, "q": q}.items()
                actual = [i for i, g in enumerate((first, second)) if g.items() <= values and terms.items() <= values]
                predicted = sites if predicates["target"].items() <= values else []
                self.assertEqual(predicted, actual, (calls, en, q))
        self.assertEqual(increments, {1, 2})


@unittest.skipUnless(os.access(example.SIM, os.X_OK), "本体が必要です")
class GuardedRepeats(example.Measured):
    catalog = repeated.Repeated.catalog
    analyze = repeated.Repeated.analyze

    def setup_guards(self, second, *, first="en", other=CALL, gap="", lines=True, keys=("gated_low",)):
        self.tree.edit_text(TB, CALL, f"if ({first}) {CALL} {gap}if ({second}) {other}")
        self.measure("+edges=0", *(["--code-coverage=line,branch"] if lines else []))
        plan = self.tree.read(PLAN)
        plan["targets"] = [t for t in plan["targets"] if t["id"] in keys]
        search = plan["bin_search"]
        for table in ("conditions", "crosses"):
            search[table] = {k: v for k, v in search[table].items() if k in keys}
        self.tree.write(PLAN, plan)

    def model(self):
        prep, sampling = self.catalog()
        return binsearch.build(prep, prep.dut.data.decode(), prep.points, sampling=sampling)

    def test_only_the_second_site_can_hit(self):
        self.setup_guards("en", first="!en")
        model = self.model()
        self.assertEqual(model.sampling["repeated"]["matching_calls"], [1])
        self.assertEqual(model.hits_per_match, 1)
        hits, wave, record = binsearch.measure(model, SIM, "01xz", 4, self.tree.path("trial"))
        self.assertEqual(hits, {"gated_low": 1})
        self.assertEqual(binsearch.sample_counts(model, wave, "01xz"), (4, hits))
        self.assertEqual(record["sample_lines"]["counts"], {"call_0": 1, "call_1": 1, "rise": 4, "fall": 4})
        self.assertEqual(record["sample_lines"]["skipped"], 6)

    def test_two_different_guards_must_both_hold_on_a_hit(self):
        self.setup_guards("!q")
        model = self.model()
        self.assertEqual(model.hits_per_match, 2)
        hits, wave, record = binsearch.measure(model, SIM, "0xz1", 4, self.tree.path("trial"))
        self.assertEqual(hits, {"gated_low": 2})
        self.assertEqual(binsearch.sample_counts(model, wave), (4, hits))
        # The second call executes four times. Only the last one hits.
        self.assertEqual(record["sample_lines"]["counts"], {"call_0": 1, "call_1": 4, "rise": 4, "fall": 4})
        self.assertEqual((record["sample_lines"]["calls"], record["sample_lines"]["skipped"]), (5, 3))

    def test_moved_call_is_rejected_even_when_total_is_correct(self):
        self.setup_guards("!en")
        model = self.model()
        _, wave, _ = binsearch.measure(model, SIM, "1000", 4, self.tree.path("trial"))
        self.measure("--code-coverage=line,branch", "+stim=1000", "+edges=4")
        measured = prepare(str(self.tree.path(PLAN))).coverage
        sites = [tuple(model.line_sites[f"call_{i}"]["source"]) for i in range(2)]
        code = tuple(replace(p, count=4 - p.count) if p.kind == "line" and p.source in sites else p
                     for p in measured.code)
        with self.assertRaises(replay.Finding) as caught:
            binsearch.check_sample_lines(model, replace(measured, code=code), wave)
        self.assertEqual(caught.exception.reason, "REPLAY_MISMATCH")

    def test_missing_outer_guard_is_rejected_before_the_first_edge(self):
        self.setup_guards("en", keys=("inverse_high",))
        with self.assertRaisesRegex(InputError, "inverse_high.*計画に不足.*en=1"):
            self.catalog()

    def test_missing_line_evidence_cannot_establish_a_multiplier(self):
        self.setup_guards("en", lines=False)
        self.assertEqual(self.catalog()[1]["repeated"]["status"], "UNAVAILABLE")

    def test_variable_increment_is_not_a_fixed_step(self):
        # For inverse_high, q == 0 implies the second call but not the first.
        self.setup_guards("!q", keys=("inverse_high",))
        with self.assertRaises(InputError):
            self.model()

    def test_different_predicates_for_unselected_bins(self):
        self.setup_guards("en", other="seen.sample(en, q, q);")
        with self.assertRaises(InputError):
            self.model()

    def test_no_union_of_two_distinct_call_sets(self):
        self.setup_guards("q", first="!q", keys=("gated_low", "gated_high"))
        with self.assertRaises(InputError):
            self.model()

    def test_no_confirmation_with_an_intervening_delay(self):
        self.setup_guards("en", gap="#1 ")
        with self.assertRaises(InputError):
            self.model()

    def test_else_site_is_not_a_second_identical_positive_guard(self):
        self.setup_guards("en", other=f"; else {CALL}")
        with self.assertRaises(InputError):
            self.model()

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_both_prefixes_for_bin_and_cross_in_one_call(self):
        self.setup_guards("en", keys=("gated_low", "inverse_high", "pairs_low_high"))
        self.tree.edit(PLAN, lambda doc: doc["bin_search"]["conditions"]["inverse_high"].update(en=1))
        analysis, rows = self.analyze(0)
        self.assertEqual(analysis["bin_search"]["hits_per_match"], 2)
        for key in ("gated_low", "pairs_low_high"):
            self.assertEqual(rows[key]["verdict"], "REACHABLE")
            for engine in ("native", "informal"):
                info = rows[key]["backends"][engine]
                self.assertEqual((info["sample"], info["witness"]), (0, "REPLAYED"))
                check = json.loads((self.out() / info["check"] / "check.json").read_bytes())
                self.assertEqual([r["hits"][key] for r in check["replays"]], [0, 2])
                for n, r in enumerate(check["replays"]):
                    counts = dict.fromkeys(("call_0", "call_1", "rise", "fall"), n)
                    self.assertEqual(r["sample_lines"]["counts"], counts)

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_opposite_guards_keep_the_first_true_threshold(self):
        self.setup_guards("!en")
        analysis, rows = self.analyze(0)
        self.assertNotIn("hits_per_match", analysis["bin_search"])
        for engine in ("native", "informal"):
            info = rows["gated_low"]["backends"][engine]
            self.assertEqual((info["sample"], info["witness"]), (2, "REPLAYED"))
            check = json.loads((self.out() / info["check"] / "check.json").read_bytes())
            self.assertEqual([r["hits"]["gated_low"] for r in check["replays"]], [1, 2])
            self.assertEqual([r["sample_lines"]["skipped"] for r in check["replays"]], [2, 3])

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_mixed_increments_withhold_search(self):
        self.setup_guards("!q", keys=("gated_low", "gated_high"))
        analysis, rows = self.analyze()
        self.assertEqual(analysis["backends"], {})
        self.assertEqual({row["reason"] for row in rows.values()}, {"SAMPLE_COUNT_UNCONFIRMED"})
