"""U5. Count the contributing sites separately for each bin of a repeated handle."""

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

PLAN = example.PLAN
KEYS = ("gated_low", "gated_high")


class CrossSites(unittest.TestCase):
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
