"""UNR #14. Consecutive if statements can both call sample, or both skip it."""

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
from test_sample_groups import FIRST, SECOND

PLAN = example.PLAN
SIM = Path(example.SIM).resolve()
SEPARATE = f"if (en) {FIRST} if (!en) {SECOND}"


@unittest.skipUnless(os.access(example.SIM, os.X_OK), "本体が必要です")
class GuardedGroups(example.Measured):
    setup_calls = groups.GroupCalls.setup_calls
    inspect = groups.GroupCalls.inspect

    def model(self):
        prep = prepare(str(self.tree.path(PLAN)))
        sampling = self.inspect()
        self.assertNotIn("paths", sampling)
        self.assertNotIn("sequence", sampling)
        return binsearch.build(prep, prep.dut.data.decode(), prep.points, sampling=sampling)

    def trial(self, model, bits):
        hits, wave, record = binsearch.measure(model, SIM, bits.ljust(4, "0"), len(bits),
                                               self.tree.path("trial-" + bits))
        return hits, wave, record["sample_lines"]

    def test_four_state_prefixes_including_zero_edges(self):
        ids = self.setup_calls(SEPARATE)
        model = self.model()
        guarded = model.sampling["guarded"]
        self.assertEqual(guarded["status"], "CHECKED")
        self.assertEqual(guarded["pulse"]["status"], "CHECKED")
        calls = guarded["calls"]
        self.assertEqual(tuple(c["instance"] for c in calls), ids)
        self.assertEqual([c["branch"] for c in calls], [[0, 32, 7], [0, 32, 39]])
        self.assertEqual([c["sample"] for c in calls], [[0, 32, 15], [0, 32, 48]])
        self.assertEqual([c["if_true"] for c in calls], [{"en": 1}, {"en": 0}])
        for n in range(5):
            bits = "01xz"[:n]
            hits, wave, lines = self.trial(model, bits)
            self.assertEqual(lines["counts"], {"rise": n, "fall": n,
                                              "call_0": bits.count("1"), "call_1": bits.count("0")})
            self.assertEqual((lines["calls"], lines["skipped"]), (min(n, 2), 2 * n - min(n, 2)))
            self.assertEqual(hits, {"other_high": int(n > 0), "gated_high": 0})
            self.assertEqual(binsearch.sample_counts(model, wave, bits), (n, hits))

    def test_reversed_execution_order(self):
        first, second = self.setup_calls(f"if (!en) {SECOND} if (en) {FIRST}")
        model = self.model()
        self.assertEqual([c["instance"] for c in model.sampling["guarded"]["calls"]], [second, first])
        hits, wave, lines = self.trial(model, "001x")
        self.assertEqual(lines["counts"], {"rise": 4, "fall": 4, "call_0": 2, "call_1": 1})
        self.assertEqual(binsearch.sample_counts(model, wave), (4, hits))

    def test_both_calls_on_one_edge_neither_on_another(self):
        self.setup_calls(f"if (en) {FIRST} if (!q) {SECOND}")
        model = self.model()
        # q is 0,1,1,0. Both calls on edge one, neither on edge two.
        for n, counts in enumerate(((1, 1), (1, 1), (2, 1), (2, 2)), 1):
            hits, wave, lines = self.trial(model, "1010"[:n])
            self.assertEqual((lines["counts"]["call_0"], lines["counts"]["call_1"]), counts)
            self.assertEqual(binsearch.sample_counts(model, wave), (n, hits))

    def test_selector_absent_from_both_hints_still_controls_unguarded_bins(self):
        ids = self.setup_calls(f"if (en) {FIRST} if (en) {SECOND}")
        plan = self.tree.read(PLAN)
        targets = deepcopy(self.original_targets[2:4])
        for target, instance in zip(targets, reversed(ids), strict=True):
            target["bin"]["instance"] = instance
        plan["targets"] = targets
        plan["bin_search"]["conditions"] = {t["id"]: {"q": 0} for t in targets}
        self.tree.write(PLAN, plan)
        model = self.model()
        hits, wave, _ = self.trial(model, "1")
        self.assertEqual(hits, {"inverse_low": 1, "inverse_high": 1})
        self.assertEqual(binsearch.sample_counts(model, wave), (1, hits))
        for bit in "0xz":
            hits, wave, lines = self.trial(model, bit)
            self.assertEqual((sum(hits.values()), lines["skipped"]), (0, 2))
            with self.assertRaises(replay.Finding) as caught:
                binsearch.sample_counts(model, wave)
            self.assertIn("省略", caught.exception.message)

    def test_equal_bin_totals_cannot_move_a_hit_to_a_skipped_call(self):
        self.setup_calls(SEPARATE)
        self.tree.edit(PLAN, lambda d: d["bin_search"]["conditions"]["other_high"].update(en=1))
        model = self.model()
        hits, wave, _ = self.trial(model, "1010")
        # The hint credits other_high on edge one. It actually hits on edge four.
        self.assertEqual(hits, {"other_high": 1, "gated_high": 1})
        with self.assertRaises(replay.Finding) as caught:
            binsearch.sample_counts(model, wave)
        self.assertEqual(caught.exception.reason, "REACH_TIME_MISMATCH")
        for text in ("サンプル 0", "call_1", "省略", "other_high"):
            self.assertIn(text, caught.exception.message)

    def test_swapping_counters_preserves_total_but_fails_check(self):
        self.setup_calls(SEPARATE)
        model = self.model()
        _, wave, _ = self.trial(model, "1000")
        plan = self.tree.read(PLAN)
        self.measure("--code-coverage=line,branch", "+stim=0111", "+edges=4")
        self.tree.write(PLAN, plan)
        measured = prepare(str(self.tree.path(PLAN))).coverage
        with self.assertRaises(replay.Finding) as caught:
            binsearch.check_sample_lines(model, measured, wave)
        self.assertEqual(caught.exception.reason, "REPLAY_MISMATCH")
        self.assertIn("call_0", caught.exception.message)

    def test_every_site_requires_its_counter_even_with_no_edges(self):
        self.setup_calls(SEPARATE)
        model = self.model()
        _, wave, _ = self.trial(model, "")
        measured = model.prep.coverage
        for key, site in model.line_sites.items():
            code = tuple(p for p in measured.code if p.kind != "line" or list(p.source) != site["source"])
            with self.subTest(site=key), self.assertRaises(replay.Finding) as caught:
                binsearch.check_sample_lines(model, replace(measured, code=code), wave)
            self.assertIn(key, caught.exception.message)

    def test_delay_between_branches(self):
        self.setup_calls(f"if (en) {FIRST} #1 if (!en) {SECOND}")
        self.assertEqual(self.inspect()["guarded"]["status"], "UNAVAILABLE")

    def test_write_between_branches(self):
        self.setup_calls(f"if (en) {FIRST} en = !en; if (!en) {SECOND}")
        self.assertEqual(self.inspect()["guarded"]["status"], "UNAVAILABLE")

    def test_missing_bench_lines_prevent_confirmation(self):
        self.setup_calls(SEPARATE, lines=False)
        with self.assertRaisesRegex(InputError, "各行の実測"):
            self.model()

    def test_dut_only_coverage_cannot_attest_to_a_call(self):
        self.setup_calls(SEPARATE)
        plan = self.tree.read(PLAN)
        self.measure("--code-coverage=line,branch", "--coverage-scope=tb.dut", "+edges=0")
        for target, row in zip(reversed(plan["targets"]), self.tree.read("runs/example-u5/once.json")["instances"],
                               strict=True):
            target["bin"]["instance"] = row["id"]
        self.tree.write(PLAN, plan)
        guarded = self.inspect()["guarded"]
        self.assertIsNone(guarded["line_sites"])
        self.assertEqual(guarded["status"], "UNAVAILABLE")

    def test_four_state_sweep_checks_every_site(self):
        self.setup_calls(SEPARATE)
        run = example.SampleChecks.sweep(self, "sweep", "--four-state", "--depth", "2")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.tree.read("sweep/summary.json")["sample_lines"],
                         {"trials": 21, "edges": 36, "calls": 18, "skipped": 54})

    def analyze(self, expected):
        run = self.run_unr("analyze", PLAN, "--rerun-baseline", "--out", "out/scan")
        self.assertEqual(run.code, expected, run.stdout + run.stderr)
        docs = self.documents()
        self.assertEqual(docs["review"]["candidates"], [])
        return docs["report"]["analysis"], self.by_id(docs)[0]

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_no_search_when_line_measurements_are_missing(self):
        self.setup_calls(SEPARATE, lines=False)
        self.check_unconfirmed()

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_delay_in_second_arm_cannot_fall_back_to_single_call(self):
        self.setup_calls(f"if (en) {FIRST} if (!en) #1 {SECOND}")
        self.check_unconfirmed()

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_write_before_second_call_cannot_fall_back_to_single_call(self):
        self.setup_calls(f"if (en) {FIRST} if (!en) begin en = en; {SECOND} end")
        self.check_unconfirmed()

    def check_unconfirmed(self):
        analysis, rows = self.analyze(4)
        self.assertEqual(analysis["backends"], {})
        self.assertEqual(analysis["baseline"]["bin_search"]["status"], "UNAVAILABLE")
        for key in ("gated_high", "other_high"):
            self.assertEqual(rows[key]["reason"], "SAMPLE_COUNT_UNCONFIRMED")

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_baseline_rejects_a_moved_hit_even_with_equal_totals(self):
        self.setup_calls(SEPARATE)
        plan = self.tree.read(PLAN)
        plan["bin_search"]["conditions"]["other_high"]["en"] = 1
        self.measure("--code-coverage=line,branch", "+stim=1010", "+edges=4")
        self.tree.write(PLAN, plan)
        run = self.run_unr("analyze", PLAN, "--rerun-baseline", "--out", "out/scan")
        self.assert_rejected(run, 2, "基準再実行", "サンプル 0", "call_1", "other_high")

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_nonempty_four_state_baseline_checks_each_call(self):
        self.setup_calls(SEPARATE)
        plan = self.tree.read(PLAN)
        self.measure("--code-coverage=line,branch", "+stim=01xz", "+edges=4")
        self.tree.write(PLAN, plan)
        analysis, rows = self.analyze(0)
        baseline = analysis["baseline"]["bin_search"]
        self.assertEqual(baseline["hits"], {"other_high": 1, "gated_high": 0})
        self.assertEqual(baseline["sample_lines"]["counts"], {"call_0": 1, "call_1": 1, "rise": 4, "fall": 4})
        self.assertEqual(baseline["sample_lines"]["skipped"], 6)
        self.assertEqual(rows["other_high"]["backends"]["native"]["sample"], 1)

    def mixed_sites(self, gap=""):
        body = (f"head.sample(en, q, !q); if (en) {FIRST} "
                f"mid.sample(en, q, !q); {gap}if (!en) {SECOND} tail.sample(en, q, !q);")
        return self.five_handles(body, {"other"})

    def five_handles(self, statement, inverted):
        self.tree.edit_text(groups.TB, "observations seen;", "observations seen, other, head, mid, tail;")
        names = ("other", "tail", "seen", "head", "mid")
        self.tree.edit_text(groups.TB, "seen = new;", " ".join(f"{name} = new;" for name in names))
        self.tree.edit_text(groups.TB, FIRST, statement)
        self.measure("--code-coverage=line,branch", "+edges=0")
        instances = self.tree.read("runs/example-u5/once.json")["instances"]
        ids = {name: row["id"] for name, row in zip(names, instances, strict=True)}
        plan = self.tree.read(PLAN)
        high = plan["targets"][1]
        plan["targets"] = []
        terms = {}
        for name in reversed(names):
            target = deepcopy(high)
            target["id"] = name
            target["bin"]["instance"] = ids[name]
            plan["targets"].append(target)
            terms[name] = {"en": 0, "q": 0} if name in inverted else {"en": 1, "q": 1}
        plan["bin_search"].update(conditions=terms, crosses={})
        self.tree.write(PLAN, plan)
        return ids

    def test_unconditional_calls_before_between_and_after_selectors(self):
        ids = self.mixed_sites()
        model = self.model()
        calls = model.sampling["guarded"]["calls"]
        order = ("head", "seen", "mid", "other", "tail")
        self.assertEqual([c["instance"] for c in calls], [ids[name] for name in order])
        self.assertEqual([c.get("if_true") for c in calls], [None, {"en": 1}, None, {"en": 0}, None])
        for bits in ("", "01xz", "1110", "xxxx"):
            hits, wave, lines = self.trial(model, bits)
            n = len(bits)
            self.assertEqual(lines["counts"], {"rise": n, "fall": n, "call_0": n, "call_1": bits.count("1"),
                                              "call_2": n, "call_3": bits.count("0"), "call_4": n})
            self.assertEqual(lines["skipped"], 2 * n - bits.count("1") - bits.count("0"))
            self.assertEqual(binsearch.sample_counts(model, wave, bits), (n, hits))

    def test_middle_call_has_no_implicit_guard_on_an_empty_baseline(self):
        self.mixed_sites()
        self.tree.edit(PLAN, lambda doc: doc["bin_search"]["conditions"]["mid"].pop("en"))
        with self.assertRaisesRegex(InputError, "mid.*計画に不足.*en=1"):
            self.inspect()

    def test_unconditional_call_does_not_hide_a_delay(self):
        self.mixed_sites("#1 ")
        self.assertEqual(self.inspect()["guarded"]["status"], "UNAVAILABLE")

    def two_choices(self, gap=""):
        body = (f"if (en) {FIRST} else {gap}head.sample(!en, !q, q); mid.sample(en, q, !q); "
                f"if (!en) {SECOND} else tail.sample(en, q, !q);")
        return self.five_handles(body, {"head", "other"})

    def test_each_else_takes_unknowns_independently(self):
        ids = self.two_choices()
        model = self.model()
        calls = model.sampling["guarded"]["calls"]
        self.assertEqual([c["instance"] for c in calls], [ids[n] for n in ("seen", "head", "mid", "other", "tail")])
        self.assertEqual([c.get("phase") for c in calls], ["then", "else", None, "then", "else"])
        for bits in ("", "01xz", "1x1z", "0z0x", "xxxx"):
            hits, wave, lines = self.trial(model, bits)
            n, ones, zeros = len(bits), bits.count("1"), bits.count("0")
            self.assertEqual(lines["counts"], {"rise": n, "fall": n, "call_0": ones, "call_1": n - ones,
                                              "call_2": n, "call_3": zeros, "call_4": n - zeros})
            self.assertEqual((lines["calls"], lines["skipped"]), (3 * n, 2 * n))
            self.assertEqual(binsearch.sample_counts(model, wave, bits), (n, hits))

    def test_both_else_only_calls_execute_on_unknowns(self):
        self.setup_calls(f"if (en) ; else {SECOND} if (!en) ; else {FIRST}")
        model = self.model()
        hits, wave, lines = self.trial(model, "01xz")
        self.assertEqual(lines["counts"], {"call_0": 3, "call_1": 3, "rise": 4, "fall": 4})
        self.assertEqual(binsearch.sample_counts(model, wave), (4, hits))

    def test_two_calls_in_one_arm_are_counted_separately(self):
        body = (f"if (en) begin {FIRST} mid.sample(en, q, !q); end else head.sample(!en, !q, q); "
                f"if (!en) {SECOND} else tail.sample(en, q, !q);")
        self.five_handles(body, {"head", "other"})
        model = self.model()
        hits, wave, lines = self.trial(model, "110x")
        self.assertEqual(lines["counts"], {"rise": 4, "fall": 4, "call_0": 2, "call_1": 2,
                                          "call_2": 2, "call_3": 1, "call_4": 3})
        self.assertEqual(binsearch.sample_counts(model, wave), (4, hits))

    def test_delay_in_an_else_arm_blocks_confirmation(self):
        self.two_choices("#1 ")
        self.assertEqual(self.inspect()["guarded"]["status"], "UNAVAILABLE")

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_both_backends_replay_the_two_choices(self):
        self.two_choices()
        _, rows = self.analyze(0)
        for key in ("seen", "head", "mid", "other", "tail"):
            first = 2 if key in ("other", "head") else 4
            for engine in ("informal", "native"):
                info = rows[key]["backends"][engine]
                self.assertEqual((info["sample"], info["witness"]), (first - 1, "REPLAYED"))
                check = json.loads((self.out() / info["check"] / "check.json").read_bytes())
                for n, prefix in zip((first - 1, first), check["replays"], strict=True):
                    ones = check["stimulus"][:n].count("1")
                    self.assertEqual(prefix["sample_lines"]["counts"],
                                     {"rise": n, "fall": n, "call_0": ones, "call_1": n - ones,
                                      "call_2": n, "call_3": n - ones, "call_4": ones})

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_both_backends_check_each_prefix_and_cross(self):
        _, second = self.setup_calls(SEPARATE)
        plan = self.tree.read(PLAN)
        inverse, cross = (deepcopy(self.original_targets[i]) for i in (2, 6))
        for target in (inverse, cross):
            target["bin"]["instance"] = second
        plan["targets"].extend((inverse, cross))
        plan["bin_search"]["conditions"]["inverse_low"] = {"en": 0, "q": 0}
        plan["bin_search"]["crosses"] = {"pairs_high_low": ["other_high", "inverse_low"]}
        self.tree.write(PLAN, plan)
        analysis, rows = self.analyze(0)
        baseline = analysis["baseline"]["bin_search"]
        self.assertEqual(baseline["sample_lines"]["counts"], {"call_0": 0, "call_1": 0, "rise": 0, "fall": 0})
        for key, first, threshold in (("other_high", 2, 2), ("gated_high", 4, 2), ("pairs_high_low", 1, 1)):
            self.assertEqual(rows[key]["verdict"], "REACHABLE")
            for engine in ("informal", "native"):
                info = rows[key]["backends"][engine]
                self.assertEqual((info["sample"], info["witness"]), (first - 1, "REPLAYED"))
                check = json.loads((self.out() / info["check"] / "check.json").read_bytes())
                self.assertEqual([r["hits"][key] for r in check["replays"]], [threshold - 1, threshold])
                for prefix, n in zip(check["replays"], (first - 1, first), strict=True):
                    bits = check["stimulus"][:n]
                    self.assertEqual(prefix["sample_lines"]["counts"],
                                     {"rise": n, "fall": n, "call_0": bits.count("1"), "call_1": bits.count("0")})
