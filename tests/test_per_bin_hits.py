"""U5. Count the contributing sites separately for each bin of a repeated handle."""

from itertools import product
import json
import os
import unittest

from kirimasim_unr import bincatalog, binsample, binsearch, replay
from kirimasim_unr.errors import InputError
from kirimasim_unr.keys import model_key
from kirimasim_unr.modelgap import Unreadable
from kirimasim_unr.scan import prepare
import test_binsearch as example
import test_guarded_repeats as guarded
from test_sample_lines import CALL, TB

PLAN = example.PLAN
KEYS = ("gated_low", "gated_high")


class CrossSites(unittest.TestCase):
    def test_every_accepted_triple_agrees_for_four_state_selectors(self):
        selectors = [(name, bit) for name in ("en", "q") for bit in (0, 1)]
        choices = [{}] + [dict(phase=phase, if_true={name: bit})
                          for phase in ("then", "else") for name, bit in selectors]
        terms = [{name: bit} for name, bit in selectors] + [
            {"en": en, "q": q} for en, q in product((0, 1), repeat=2)]
        for guards in product(choices, repeat=3):
            for term in terms:
                calls = [dict(g, conditions={"target": term}) for g in guards]
                try:
                    sites, conditions = binsample._per_bin_sites(calls, {})
                except Unreadable:
                    continue
                for en, q in product((0, 1, "x", "z"), repeat=2):
                    values = {"en": en, "q": q}
                    actual = []
                    for i, g in enumerate(guards):
                        active = all(values[k] == v for k, v in g.get("if_true", {}).items())
                        if g.get("phase") == "else":
                            active = not active
                        if active and all(values[k] == v for k, v in term.items()):
                            actual.append(i)
                    expected = sites["target"] if conditions["target"].items() <= values.items() else []
                    self.assertEqual(expected, actual, (guards, term, values))

    def test_else_does_not_supply_a_missing_binary_term(self):
        calls = [dict(phase="else", if_true={"en": 0}, conditions={"inverse_high": {"q": 0}})]
        with self.assertRaises(Unreadable):
            binsample._per_bin_sites(calls, {})

    def test_only_shared_calls_contribute(self):
        terms = {"a": {"en": 1, "q": 0}, "b": {"en": 1, "q": 1}}
        calls = [{"if_true": guard, "conditions": terms} for guard in ({"en": 1}, {"q": 0})]
        sites, predicates = binsample._per_bin_sites(calls, {"pair": ("a", "b")})
        self.assertEqual(sites, {"a": [0, 1], "b": [0], "pair": [0]})
        self.assertEqual(predicates, terms)
        # The contradictory cross still has both terms in its monitor.
        calls[0]["if_true"] = {"q": 1}
        with self.assertRaises(Unreadable):
            binsample._per_bin_sites(calls, {"pair": ("a", "b")})


@unittest.skipUnless(os.access(example.SIM, os.X_OK), "本体が必要です")
class PerBinHits(example.Measured):
    setup_guards = guarded.GuardedRepeats.setup_guards

    def model(self):
        prep = prepare(str(self.tree.path(PLAN)))
        catalog = bincatalog.check(guarded.SIM, prep, prep.plan.bin_search, self.tree.root, per_bin_hits=True)
        return binsearch.build(prep, prep.dut.data.decode(), prep.points, sampling=catalog["sampling"])

    def analyze_bins(self, expected=0):
        run = self.run_unr("analyze", PLAN, "--per-bin-hits", "--rerun-baseline", "--out", "out/scan")
        self.assertEqual(run.code, expected, run.stdout + run.stderr)
        docs = self.documents()
        self.assertEqual(docs["review"]["candidates"], [])
        return docs["report"]["analysis"], *self.by_id(docs)

    def setup_sequence(self, statements, threshold=2):
        self.tree.edit_text(TB, CALL, statements)
        if threshold != 2:
            self.tree.edit_text(TB, "option.at_least = 2;", f"option.at_least = {threshold};")
        self.measure("--code-coverage=line,branch", "+edges=0")
        plan = self.tree.read(PLAN)
        plan["targets"] = [t for t in plan["targets"] if t["id"] in KEYS]
        for target in plan["targets"]:
            target["bin"]["at_least"] = threshold
        search = plan["bin_search"]
        search["conditions"] = {k: search["conditions"][k] for k in KEYS}
        search["crosses"] = {}
        self.tree.write(PLAN, plan)

    def test_baseline_evidence_is_required(self):
        self.setup_guards("!q", keys=KEYS)
        run = self.run_unr("analyze", PLAN, "--per-bin-hits", "--out", "out/scan")
        self.assertEqual(run.code, 2)
        self.assertIn("--rerun-baseline", run.stderr)
        self.assertFalse(self.out().exists())

    def test_separate_sites_with_the_same_increment(self):
        self.setup_guards("q", first="!q", keys=KEYS)
        model = self.model()
        self.assertEqual(model.sampling["repeated"]["matching_calls_by_bin"], {"gated_low": [0], "gated_high": [1]})
        hits, wave, execution = binsearch.measure(model, guarded.SIM, "x1z1", 4, self.tree.path("trial"))
        self.assertEqual(hits, {"gated_low": 1, "gated_high": 1})
        self.assertEqual(binsearch.sample_counts(model, wave, "x1z1"), (4, hits))
        self.assertEqual(execution["sample_lines"]["counts"], {"call_0": 2, "call_1": 2, "rise": 4, "fall": 4})

    def test_invalid_hint_fails_even_at_zero_edges(self):
        self.setup_guards("!q", keys=KEYS)
        self.tree.edit(PLAN, lambda doc: doc["bin_search"]["conditions"]["gated_high"].pop("en"))
        with self.assertRaisesRegex(InputError, "gated_high.*en=1"):
            self.model()

    def test_moved_site_with_equal_count_fails_replay(self):
        self.setup_guards("!q", keys=KEYS)
        model = self.model()
        _, wave, _ = binsearch.measure(model, guarded.SIM, "1100", 2, self.tree.path("trial"))
        model.sampling["repeated"]["matching_calls_by_bin"]["gated_high"] = [1]
        with self.assertRaises(replay.Finding) as caught:
            binsearch.sample_counts(model, wave)
        self.assertEqual(caught.exception.reason, "REACH_TIME_MISMATCH")

    def test_four_state_sweep_with_reversed_guards(self):
        self.setup_guards("en", first="q", keys=KEYS)
        result = example.SampleChecks.sweep(self, "mixed", "--per-bin-hits", "--four-state", "--depth", "3")
        self.assertEqual(result.returncode, 0, result.stderr)
        record = self.tree.read("mixed/summary.json")
        self.assertEqual(record["trials"], 85)
        self.assertEqual(record["hits_per_match_by_bin"], {"gated_low": 1, "gated_high": 2})
        self.assertEqual([record["first"][k]["edges"] for k in KEYS], [3, 2])

    def test_matching_crosses_on_opposite_sites(self):
        self.setup_guards("q", first="!q", keys=(*KEYS, "inverse_high", "inverse_low",
                                                "pairs_low_high", "pairs_high_low"))
        model = self.model()
        calls = model.sampling["repeated"]["matching_calls_by_bin"]
        self.assertEqual((calls["pairs_low_high"], calls["pairs_high_low"]), ([0], [1]))
        hits, wave, _ = binsearch.measure(model, guarded.SIM, "11z1", 4, self.tree.path("trial"))
        self.assertEqual((hits["pairs_low_high"], hits["pairs_high_low"]), (2, 1))
        self.assertEqual(binsearch.sample_counts(model, wave), (4, hits))

    def test_unconditional_call_between_guards(self):
        self.setup_sequence(f"if (!q) {CALL} {CALL} if (en) {CALL}")
        model = self.model()
        calls = model.sampling["repeated"]["matching_calls_by_bin"]
        self.assertEqual(calls, {"gated_low": [0, 1, 2], "gated_high": [1, 2]})
        hits, wave, run = binsearch.measure(model, guarded.SIM, "x1z1", 4, self.tree.path("trial"))
        self.assertEqual(hits, {"gated_low": 3, "gated_high": 2})
        self.assertEqual(binsearch.sample_counts(model, wave, "x1z1"), (4, hits))
        self.assertEqual(run["sample_lines"]["counts"],
                         {"call_0": 2, "call_1": 4, "call_2": 2, "rise": 4, "fall": 4})
        self.assertEqual(run["sample_lines"]["skipped"], 4)

    def test_consecutive_calls_in_one_arm(self):
        self.setup_sequence(f"if (en) begin {CALL} {CALL} end")
        model = self.model()
        hits, wave, run = binsearch.measure(model, guarded.SIM, "0x1z", 4, self.tree.path("trial"))
        self.assertEqual(hits, {"gated_low": 2, "gated_high": 0})
        self.assertEqual(binsearch.sample_counts(model, wave), (4, hits))
        self.assertEqual((run["sample_lines"]["calls"], run["sample_lines"]["skipped"]), (2, 6))

    def test_unknown_selector_executes_both_else_calls_without_gated_hits(self):
        self.setup_sequence(f"if (!en) {CALL} else begin {CALL} {CALL} end")
        model = self.model()
        self.assertEqual(model.sampling["repeated"]["matching_calls_by_bin"], dict.fromkeys(KEYS, [1, 2]))
        hits, wave, run = binsearch.measure(model, guarded.SIM, "xz01", 4, self.tree.path("trial"))
        self.assertEqual(hits, {"gated_low": 2, "gated_high": 0})
        self.assertEqual(binsearch.sample_counts(model, wave, "xz01"), (4, hits))
        self.assertEqual(run["sample_lines"]["counts"],
                         {"call_0": 1, "call_1": 3, "call_2": 3, "rise": 4, "fall": 4})

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_different_numbers_of_calls_on_opposite_arms(self):
        self.setup_sequence(f"if (!q) {CALL} else begin {CALL} {CALL} end")
        analysis, rows, _ = self.analyze_bins()
        self.assertEqual(analysis["bin_search"]["hits_per_match_by_bin"], {"gated_low": 1, "gated_high": 2})
        for key, sample, before in (("gated_low", 2, 1), ("gated_high", 1, 0)):
            for engine in ("native", "informal"):
                info = rows[key]["backends"][engine]
                self.assertEqual((info["sample"], info["witness"]), (sample, "REPLAYED"))
                check = json.loads((self.out() / info["check"] / "check.json").read_bytes())
                self.assertEqual(check["reach_time"], {"before": before, "through": 2, "at_least": 2})

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_threshold_jump_and_exact_hit_in_one_search(self):
        self.setup_sequence(f"{CALL} if (!q) {CALL} if (en) {CALL}", threshold=4)
        analysis, rows, _ = self.analyze_bins()
        self.assertEqual(analysis["bin_search"]["hits_per_match_by_bin"], {"gated_low": 3, "gated_high": 2})
        for key, sample, before, through in (("gated_low", 2, 3, 6), ("gated_high", 3, 2, 4)):
            for engine in ("native", "informal"):
                info = rows[key]["backends"][engine]
                self.assertEqual((info["sample"], info["witness"]), (sample, "REPLAYED"))
                check = json.loads((self.out() / info["check"] / "check.json").read_bytes())
                self.assertEqual(check["reach_time"], {"before": before, "through": through, "at_least": 4})

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_delay_before_final_call_rejects_the_whole_sequence(self):
        self.setup_sequence(f"{CALL} if (!q) {CALL} #1 {CALL}")
        analysis, rows, _ = self.analyze_bins(4)
        self.assertEqual(analysis["backends"], {})
        self.assertEqual({row["reason"] for row in rows.values()}, {"SAMPLE_COUNT_UNCONFIRMED"})

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_different_unselected_predicate_in_last_call(self):
        self.setup_sequence(f"{CALL} if (en) {CALL} seen.sample(en, q, q);")
        analysis, rows, _ = self.analyze_bins(4)
        self.assertEqual(analysis["backends"], {})
        self.assertEqual({row["reason"] for row in rows.values()}, {"SAMPLE_COUNT_UNCONFIRMED"})

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_mixed_first_crossings_and_keys(self):
        self.setup_guards("!q", keys=KEYS)
        analysis, rows, manifest = self.analyze_bins()
        steps = {"gated_low": 2, "gated_high": 1}
        self.assertEqual(analysis["bin_search"]["hits_per_match_by_bin"], steps)
        self.assertNotIn("hits_per_match", analysis["bin_search"])
        self.assertFalse(analysis["bin_search"]["proof"])
        prep = prepare(str(self.tree.path(PLAN)))
        for point in prep.points:
            key = point.target.id
            step = steps[key]
            self.assertEqual(manifest[key]["model_key"],
                             model_key(prep.plan, point.target, [prep.dut.sha256], bin_hits_per_match=step))
            self.assertEqual(rows[key]["verdict"], "REACHABLE")
            for engine in ("native", "informal"):
                info = rows[key]["backends"][engine]
                self.assertEqual((info["sample"], info["witness"]), (0 if step == 2 else 3, "REPLAYED"))
                check = json.loads((self.out() / info["check"] / "check.json").read_bytes())
                before, through = check["replays"]
                self.assertEqual((before["hits"][key], through["hits"][key]), (2 - step, 2))
                self.assertEqual(through["states"][-1]["hits_per_match_by_bin"], {key: step})

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_covered_member_still_has_its_own_step_during_replay(self):
        self.setup_guards("en", first="!q", keys=KEYS)
        self.measure("--code-coverage=line", "+stim=1000", "+edges=1")
        analysis, rows, _ = self.analyze_bins()
        self.assertEqual(analysis["baseline"]["bin_search"]["hits"], {"gated_low": 2, "gated_high": 0})
        self.assertEqual(rows["gated_high"]["verdict"], "REACHABLE")
        for engine in ("native", "informal"):
            path = self.out() / rows["gated_high"]["backends"][engine]["check"]
            check = json.loads((path / "check.json").read_bytes())
            self.assertEqual(check["replays"][-1]["hits"], {"gated_low": 4, "gated_high": 2})

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_variable_increment_remains_unconfirmed(self):
        self.setup_guards("!q", keys=("inverse_high",))
        analysis, rows, _ = self.analyze_bins(4)
        self.assertEqual(analysis["backends"], {})
        self.assertEqual(rows["inverse_high"]["reason"], "SAMPLE_COUNT_UNCONFIRMED")

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_missing_lines_remain_unconfirmed(self):
        self.setup_guards("!q", lines=False, keys=KEYS)
        analysis, rows, _ = self.analyze_bins(4)
        self.assertEqual(analysis["backends"], {})
        self.assertEqual({row["reason"] for row in rows.values()}, {"SAMPLE_COUNT_UNCONFIRMED"})
