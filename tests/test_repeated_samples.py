"""UNR #13. Two calls on one handle can cross a threshold on the same edge."""

from dataclasses import replace
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from kirimasim_unr import bincatalog, binsearch, replay
from kirimasim_unr.errors import InputError
from kirimasim_unr.keys import model_key
from kirimasim_unr.scan import prepare
from support import sha256_file
import test_binsearch as example
from test_sample_lines import CALL, TB

SIM = Path(example.SIM).resolve()
PLAN = example.PLAN


@unittest.skipUnless(os.access(example.SIM, os.X_OK), "本体が必要です")
class Repeated(example.Measured):
    def setup_calls(self, second=CALL, *, gap=" ", options=("--code-coverage=line,branch",), edges=0):
        self.tree.edit_text(TB, CALL, CALL + gap + second)
        self.measure(*options, "+stim=1000", f"+edges={edges}")

    def catalog(self):
        prep = prepare(str(self.tree.path(PLAN)))
        result = bincatalog.check(SIM, prep, prep.plan.bin_search, self.tree.root)
        self.assertEqual(result["status"], "CHECKED")
        return prep, result["sampling"]

    def test_distinct_sites_one_constructor_one_pulse(self):
        self.setup_calls()
        prep, sampling = self.catalog()
        repeat = sampling["repeated"]
        self.assertEqual(repeat["status"], "CHECKED")
        self.assertEqual(repeat["instance"], list(prep.points[0].bin_row.ref.instance))
        self.assertEqual([c["sample"] for c in repeat["calls"]], [[0, 32, 7], [0, 32, 31]])
        for call in repeat["calls"]:
            self.assertEqual(call["conditions"], prep.plan.data["bin_search"]["conditions"])
        self.assertEqual(repeat["pulse"]["status"], "CHECKED")
        self.assertEqual(set(repeat["line_sites"]), {"rise", "fall", "call_0", "call_1"})

    def test_first_guard_cannot_be_hidden_by_the_second_call(self):
        self.setup_calls()
        self.tree.edit_text(TB, CALL + " " + CALL, "seen.sample(!en, q, !q); " + CALL)
        self.measure("--code-coverage=line", "+edges=0")
        with self.assertRaisesRegex(InputError, "gated_low.*採取条件"):
            self.catalog()

    def test_second_call_cannot_supply_a_different_cross_member(self):
        self.setup_calls("seen.sample(en, q, q);")
        with self.assertRaisesRegex(InputError, "inverse_low.*採取条件"):
            self.catalog()

    def test_intervening_delay(self):
        self.setup_calls(gap=" #1 ")
        self.assertNotIn("repeated", self.catalog()[1])

    def test_intervening_signal_change(self):
        self.setup_calls(gap=" en = !en; ")
        self.assertNotIn("repeated", self.catalog()[1])

    def test_missing_bench_lines_do_not_confirm_two_hits(self):
        self.setup_calls(options=("--code-coverage=line", "--coverage-scope=tb.dut"))
        self.assertEqual(self.catalog()[1]["repeated"]["status"], "UNAVAILABLE")

    def test_a_combined_count_cannot_hide_a_missing_call(self):
        self.setup_calls(edges=1)
        prep, sampling = self.catalog()
        model = binsearch.build(prep, prep.dut.data.decode(), [], sampling=sampling)
        _, wave, _ = binsearch.measure(model, SIM, "1000", 1, self.tree.root / "trial")
        code = tuple(replace(p, count=2 if p.source[2] == 7 else 0)
                     if p.kind == "line" and p.source[1] == 32 else p for p in prep.coverage.code)
        with self.assertRaises(replay.Finding) as caught:
            binsearch.check_sample_lines(model, replace(prep.coverage, code=code), wave)
        self.assertEqual(caught.exception.reason, "REPLAY_MISMATCH")

    def test_first_crossing_is_necessary_even_when_both_counts_agree(self):
        self.setup_calls()
        prep, sampling = self.catalog()
        model = binsearch.build(prep, prep.dut.data.decode(), prep.points, sampling=sampling)
        # The low bin hits twice on edge one, then twice again on edge three.
        witness = replay.Witness(2, [("en", 1)], [{"en": "1"}] * 3, list(prep.plan.inputs))
        with self.assertRaises(replay.Finding) as caught:
            binsearch.check(model, "gated_low", SIM, witness, self.tree.path("late"))
        self.assertEqual(caught.exception.reason, "REACH_TIME_MISMATCH")
        self.assertIn("2 → 4", caught.exception.message)

    def test_a_spurious_extra_hit_cannot_satisfy_the_threshold(self):
        self.setup_calls()
        prep, sampling = self.catalog()
        model = binsearch.build(prep, prep.dut.data.decode(), prep.points, sampling=sampling)
        witness = replay.Witness(0, [("en", 1)], [{"en": "1"}], list(prep.plan.inputs))
        measure = binsearch.measure

        def extra_hit(*args):
            hits, wave, record = measure(*args)
            if hits["gated_low"]:
                hits["gated_low"] += 1
            return hits, wave, record

        with patch.object(binsearch, "measure", side_effect=extra_hit), self.assertRaises(replay.Finding) as caught:
            binsearch.check(model, "gated_low", SIM, witness, self.tree.path("extra"))
        self.assertEqual(caught.exception.reason, "REACH_TIME_MISMATCH")

    def test_four_state_guards_and_crosses(self):
        self.setup_calls()
        run = example.SampleChecks.sweep(self, "all", "--four-state", "--depth", "2")
        self.assertEqual(run.returncode, 0, run.stderr)
        result = self.tree.read("all/summary.json")
        self.assertEqual(result["sample_lines"], {"trials": 21, "edges": 36, "calls": 72, "skipped": 0})
        self.assertEqual(result["first"]["gated_low"]["edges"], 1)
        self.assertEqual(result["first"]["gated_high"]["edges"], 2)
        self.assertNotIn("pairs_high_high", result["first"])

    def analyze(self, expected=4):
        run = self.run_unr("analyze", PLAN, "--rerun-baseline", "--out", "out/scan")
        self.assertEqual(run.code, expected, run.stdout + run.stderr)
        docs = self.documents()
        self.assertEqual(docs["review"]["candidates"], [])
        return docs["report"]["analysis"], self.by_id(docs)[0]

    def check_replay(self, rows, key, edges, before, through, threshold):
        row = rows[key]
        self.assertEqual(row["verdict"], "REACHABLE", row)
        for engine in ("informal", "native"):
            info = row["backends"][engine]
            self.assertEqual((info["witness"], info["sample"]), ("REPLAYED", edges - 1))
            check = json.loads((self.out() / info["check"] / "check.json").read_bytes())
            self.assertEqual(check["reach_time"], {"before": before, "through": through, "at_least": threshold})
            self.assertEqual([r["hits"][key] for r in check["replays"]], [before, through])
            for prefix in check["replays"]:
                self.assertEqual(prefix["sample_lines"]["counts"],
                                 dict.fromkeys(("call_0", "call_1", "rise", "fall"), prefix["edges"]))

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_unmeasured_calls_with_nonzero_baseline_withhold_search(self):
        self.setup_calls(options=(), edges=1)
        analysis, rows = self.analyze()
        self.assertEqual(analysis["backends"], {})
        self.assertEqual(analysis["baseline"]["bin_search"]["status"], "UNAVAILABLE")
        self.assertEqual(rows["gated_low"]["reason"], "ALREADY_HIT")
        self.assertEqual(rows["gated_high"]["reason"], "SAMPLE_COUNT_UNCONFIRMED")
        self.assertNotIn("bin_search", analysis)

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_first_edge_exact_and_overshoot(self):
        self.setup_calls()
        analysis, rows = self.analyze()
        self.assertEqual(analysis["baseline"]["bin_search"]["sample_lines"]["calls"], 0)
        model = analysis["bin_search"]
        self.assertEqual(model["hits_per_match"], 2)
        self.assertEqual(model["sha256"], sha256_file(self.out() / model["source"]))
        prep = prepare(str(self.tree.path(PLAN)))
        target = prep.points[0].target
        key = self.by_id(self.documents())[1]["gated_low"]["model_key"]
        self.assertEqual(key, model_key(prep.plan, target, [prep.dut.sha256], bin_hits_per_match=2))
        self.assertNotEqual(key, model_key(prep.plan, target, [prep.dut.sha256]))
        self.check_replay(rows, "gated_low", 1, 0, 2, 2)
        self.check_replay(rows, "gated_high", 2, 0, 2, 2)
        self.check_replay(rows, "pairs_low_high", 1, 0, 2, 1)
        self.assertEqual(rows["pairs_low_low"]["verdict"], "INCONCLUSIVE")

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_three_hits_need_two_matching_edges_even_after_a_baseline_hit(self):
        self.tree.edit_text(TB, "option.at_least = 2;", "option.at_least = 3;")
        self.setup_calls(edges=1)
        plan = self.tree.read(PLAN)
        for target in plan["targets"][:2]:
            target["bin"]["at_least"] = 3
        self.tree.write(PLAN, plan)
        analysis, rows = self.analyze()
        baseline = analysis["baseline"]["bin_search"]
        self.assertEqual((baseline["sample_lines"]["calls"], baseline["hits"]["gated_low"]), (2, 2))
        self.check_replay(rows, "gated_low", 3, 2, 4, 3)
        self.check_replay(rows, "gated_high", 4, 2, 4, 3)
