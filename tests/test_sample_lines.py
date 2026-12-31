"""U5. Match execution of sample statements and both clock writes to the waveform."""

from dataclasses import replace
import json
import os
from pathlib import Path
import unittest

from kirimasim_unr import bincatalog, binsearch, replay
from kirimasim_unr.scan import prepare
import test_binsearch as example
import test_binsample as sites

TB = "docs/example-u5/tb.sv"
CALL = "seen.sample(en, q, !q);"
SIM = Path(example.SIM).resolve()


@unittest.skipUnless(os.access(example.SIM, os.X_OK), "本体が必要です")
class SampleLines(example.Measured):
    def build(self, statement=CALL, *options):
        if statement != CALL:
            self.tree.edit_text(TB, CALL, statement)
        self.measure("--code-coverage=line,branch", *options, "+edges=0")
        prep = prepare(str(self.tree.path(example.PLAN)))
        catalog = bincatalog.check(SIM, prep, prep.plan.bin_search, self.tree.root)
        self.assertEqual(catalog["status"], "CHECKED", catalog)
        model = binsearch.build(prep, prep.dut.data.decode(), [])
        return replace(model, sampling=catalog["sampling"])

    def measured(self, model, bits):
        path = self.tree.root / ("run-" + bits)
        _, _, execution = binsearch.measure(model, SIM, bits.ljust(4, "0"), len(bits), path)
        return execution["sample_lines"]

    def test_call_on_every_pulse_including_zero_edges(self):
        model = self.build()
        for bits in ("", "1", "10xz"):
            row = self.measured(model, bits)
            self.assertEqual((row["edges"], row["calls"], row["skipped"]), (len(bits), len(bits), 0))
            self.assertEqual(row["counts"], dict.fromkeys(("rise", "fall", "call"), len(bits)))

    def test_unknowns_take_the_else_path(self):
        model = self.build(f"if (!en) {CALL} else {CALL}")
        self.assertEqual(self.measured(model, "01xz")["counts"], {"rise": 4, "fall": 4, "then": 1, "else": 3})

    def test_no_call_on_bypass(self):
        model = self.build(f"if (en) {CALL}")
        row = self.measured(model, "xz10")
        self.assertEqual(row["counts"], {"rise": 4, "fall": 4, "then": 1})
        self.assertEqual((row["calls"], row["skipped"]), (1, 3))

    def test_else_only_includes_x_and_z(self):
        model = self.build(f"if (en) ; else {CALL}")
        row = self.measured(model, "xz10")
        self.assertEqual(row["counts"], {"rise": 4, "fall": 4, "else": 3})
        self.assertEqual(row["skipped"], 1)

    def test_vector_branch_uses_the_whole_ascending_word(self):
        sites.SampleSite.vector(self, "2'b10 == cmd")
        call = "seen.sample(2'b10 == cmd, q, !q);"
        self.tree.edit_text(TB, call, f"if (cmd == 2'b10) {call} else {call}")
        model = self.build()
        _, _, record = binsearch.measure(model, SIM, "10011xx0", 4, self.tree.root / "words")
        self.assertEqual(record["sample_lines"]["counts"], {"rise": 4, "fall": 4, "then": 1, "else": 3})

    def test_dut_scope_cannot_attest_to_bench_lines(self):
        model = self.build(CALL, "--coverage-scope=tb.dut")
        self.assertIsNone(model.sampling["line_sites"])
        _, _, record = binsearch.measure(model, SIM, "1111", 4, self.tree.root / "scoped")
        self.assertNotIn("sample_lines", record)

    def test_do_not_treat_two_calls_as_one(self):
        self.assertNotIn("line_sites", self.build(f"{CALL} {CALL}").sampling)

    def test_swapped_paths_cannot_hide_behind_the_same_call_total(self):
        model = self.build(f"if (en) {CALL} else {CALL}")
        _, wave, _ = binsearch.measure(model, SIM, "1000", 4, self.tree.root / "trial")
        self.measure("--code-coverage=line,branch", "+stim=0111")
        other = prepare(str(self.tree.path(example.PLAN))).coverage
        with self.assertRaises(replay.Finding) as caught:
            binsearch.check_sample_lines(model, other, wave)
        self.assertEqual(caught.exception.reason, "REPLAY_MISMATCH")
        self.assertIn("then", caught.exception.message)

    def test_unavailable_pulse_never_gets_line_confirmation(self):
        self.tree.edit_text(TB, "logic clk = 0", "logic clk = 1")
        self.assertIsNone(self.build().sampling["line_sites"])

    def test_wrong_clock_count_or_missing_call_with_no_bin_hit(self):
        model = self.build()
        _, wave, _ = binsearch.measure(model, SIM, "0000", 0, self.tree.root / "trial")
        measured = model.prep.coverage
        for key, site in model.sampling["line_sites"].items():
            original, = [p for p in measured.code if p.kind == "line" and list(p.source) == site["source"]]
            others = tuple(p for p in measured.code if p is not original)
            for code in (others, (*others, replace(original, count=1)), (*others, original, original)):
                with self.subTest(site=key, rows=len(code)), self.assertRaises(replay.Finding) as caught:
                    binsearch.check_sample_lines(model, replace(measured, code=code), wave)
                self.assertEqual(caught.exception.reason, "REPLAY_MISMATCH")

    def test_sweep_all_two_edge_inputs_including_unknowns(self):
        self.tree.edit_text(TB, CALL, f"if (en) {CALL}")
        self.measure("--code-coverage=line", "+edges=0")
        self.tree.edit(example.PLAN, lambda doc: doc["bin_search"].update(
            conditions={"gated_low": {"en": 1, "q": 0}}, crosses={}))
        run = example.SampleChecks.sweep(self, "all", "--four-state", "--depth", "2")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        # 4 single-edge and 16 two-edge trials. One value out of four calls sample.
        self.assertEqual(self.tree.read("all/summary.json")["sample_lines"],
                         {"trials": 21, "edges": 36, "calls": 9, "skipped": 27})

    @unittest.skipUnless(example.TOOLS, "本体と両検証器が必要です")
    def test_baseline_and_both_replay_prefixes(self):
        self.tree.edit_text(TB, CALL, f"if (en) {CALL} else {CALL}")
        self.measure("--code-coverage=line,branch", "+once")
        run = self.run_unr("analyze", example.PLAN, "--rerun-baseline", "--out", "out/scan")
        self.assertEqual(run.code, 4, run.stdout + run.stderr)
        docs = self.documents()
        self.assertEqual(docs["review"]["candidates"], [])
        baseline = docs["report"]["analysis"]["baseline"]["bin_search"]
        self.assertEqual(baseline["sample_lines"]["counts"], {"then": 2, "else": 2, "rise": 4, "fall": 4})
        result = self.by_id(docs)[0]["gated_high"]
        for backend in ("native", "informal"):
            check = self.out() / result["backends"][backend]["check"] / "check.json"
            replays = json.loads(check.read_text())["replays"]
            self.assertEqual([r["sample_lines"]["calls"] for r in replays], [3, 4])
            for r in replays:
                self.assertEqual(r["sample_lines"]["counts"]["then"], r["edges"])
                self.assertEqual(r["sample_lines"]["counts"]["else"], 0)
