"""U5. Check the two paths around explicit sampling without assuming a call per edge."""

import os
from pathlib import Path
import unittest

from kirimasim_unr import bincatalog
from kirimasim_unr.errors import InputError
from kirimasim_unr.scan import prepare
import test_binsearch as example

CALL = "seen.sample(en, q, !q);"
INVERT = "seen.sample(!en, q, !q);"


@unittest.skipUnless(os.access(example.SIM, os.X_OK), "未実施: KIRIMASIM が必要です")
class Alternatives(example.Measured):
    def inspect(self, replacement):
        self.tree.edit_text("docs/example-u5/tb.sv", CALL, replacement)
        self.measure("+edges=0")
        prep = prepare(str(self.tree.path(example.PLAN)))
        catalog = bincatalog.check(Path(example.SIM).resolve(), prep, prep.plan.bin_search, self.tree.root)
        self.assertEqual(catalog["status"], "CHECKED", catalog)
        sample = catalog["sampling"]
        self.assertEqual(sample["status"], "UNAVAILABLE")  # Still no single unconditional call.
        self.assertNotIn("conditions", sample)
        return sample

    def test_equal_arms_preserve_both_sample_positions(self):
        paths = self.inspect(f"if (en) {CALL} else {CALL}")["paths"]
        self.assertEqual(paths["branch"], [0, 32, 7])
        self.assertEqual(paths["if_true"], {"en": 1})
        self.assertEqual([paths[arm]["sample"] for arm in ("then", "else")], [[0, 32, 15], [0, 32, 44]])
        self.assertEqual(paths["clock_write"], [0, 33, 7])
        self.assertEqual(paths["pulse"]["status"], "CHECKED")
        expected = self.tree.read(example.PLAN)["bin_search"]["conditions"]
        self.assertEqual(set(paths["common"]), set(expected))
        for arm in ("then", "else"):
            self.assertEqual(paths[arm]["conditions"], expected)

    @unittest.skipUnless(example.TOOLS, "未実施: 両検証器が必要です")
    def test_checked_paths_still_use_the_original_counter(self):
        self.inspect(f"if (en) {CALL} else {CALL}")
        run = self.run_unr("analyze", example.PLAN, "--rerun-baseline", "--out", "out/recheck")
        self.assertEqual(run.code, 4, run.stdout + run.stderr)
        docs = self.documents("recheck")
        rows = self.by_id(docs)[0]
        self.assertEqual(docs["review"]["candidates"], [])
        for name, sample in (("gated_low", 2), ("gated_high", 3)):
            for backend in ("informal", "native"):
                result = rows[name]["backends"][backend]
                self.assertEqual((result["witness"], result["sample"]), ("REPLAYED", sample))

    def test_common_wrong_guard_is_detected_without_edges(self):
        with self.assertRaisesRegex(InputError, "gated_low.*採取条件"):
            self.inspect(f"if (q) {INVERT} else {INVERT}")

    def test_common_bins_are_checked_even_if_another_bin_differs(self):
        self.tree.edit(example.PLAN, lambda d: d["bin_search"]["conditions"]["inverse_low"].update(q=0))
        with self.assertRaisesRegex(InputError, "inverse_low.*採取条件"):
            self.inspect(f"if (q) {INVERT} else {CALL}")

    def test_do_not_merge_different_conditions(self):
        paths = self.inspect(f"if (!en) {INVERT} else {CALL}")["paths"]
        self.assertEqual(paths["if_true"], {"en": 0})
        self.assertEqual(set(paths["common"]), {"inverse_low", "inverse_high"})
        self.assertEqual(paths["then"]["conditions"]["gated_low"], {"en": 0, "q": 0})
        self.assertEqual(paths["else"]["conditions"]["gated_low"], {"en": 1, "q": 0})

    def test_bypass_is_not_a_sample(self):
        paths = self.inspect(f"if (en) {CALL}")["paths"]
        self.assertIsNone(paths["else"])
        self.assertEqual(paths["common"], [])
        self.assertEqual(paths["then"]["conditions"]["inverse_high"], {"q": 0})

    def test_false_path_does_not_imply_binary_zero(self):
        paths = self.inspect(f"if (en) ; else {CALL}")["paths"]
        self.assertIsNone(paths["then"])
        self.assertEqual(paths["if_true"], {"en": 1})
        self.assertEqual(paths["common"], [])
        self.assertNotIn("if_false", paths)

    def test_two_samples_on_one_path(self):
        self.assertNotIn("paths", self.inspect(f"if (en) begin {CALL} {CALL} end else {CALL}"))

    def test_write_after_a_sample(self):
        self.assertNotIn("paths", self.inspect(f"if (en) begin {CALL} en = 0; end else {CALL}"))

    def test_wait_in_one_arm(self):
        self.assertNotIn("paths", self.inspect(f"if (en) {CALL} else #1 {CALL}"))

    def test_unrelated_clock_drive(self):
        self.tree.edit_text("docs/example-u5/tb.sv", "edges = 4;", "clk = 1; #1 clk = 0; edges = 4;")
        self.assertNotIn("paths", self.inspect(f"if (en) {CALL} else {CALL}"))
