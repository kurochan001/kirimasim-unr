"""Report differences between plan hints and actual sample predicates."""

import os
from pathlib import Path
import unittest

from kirimasim_unr import bincatalog, binsample
from kirimasim_unr.errors import InputError
from kirimasim_unr.scan import prepare
import test_binsearch as example


class ConditionDifference(unittest.TestCase):
    def test_equal_terms_in_different_order(self):
        self.assertEqual(binsample._condition_difference({"q": 0, "en": 1}, {"en": 1, "q": 0}), "")

    def test_all_categories_are_sorted_and_unchanged_terms_are_omitted(self):
        plan = {"q": 1, "mode": 3, "ready": 0, "en": 0, "busy": 1}
        actual = {"valid": 0, "q": 0, "mode": 3, "en": 1, "cmd": 2}
        self.assertEqual(binsample._condition_difference(plan, actual),
                         "計画に不足（cmd=2、valid=0）。計画に余分（busy=1、ready=0）。"
                         "値の違い（en は計画 0、展開後 1、q は計画 1、展開後 0）")


@unittest.skipUnless(os.access(example.SIM, os.X_OK), "未実施: KIRIMASIM が必要です")
class SamplingDiagnostics(example.Measured):
    def change(self, key, terms):
        self.measure("--code-coverage=line,branch", "+edges=0")
        self.tree.edit(example.PLAN, lambda doc: doc["bin_search"]["conditions"].update({key: terms}))

    def check_difference(self, key, terms, expected):
        self.change(key, terms)
        prep = prepare(str(self.tree.path(example.PLAN)))
        with self.assertRaises(InputError) as error:
            bincatalog.check(Path(example.SIM), prep, prep.plan.bin_search, self.tree.root)
        self.assertEqual(error.exception.field, f"bin_search.conditions.{key}")
        self.assertTrue(str(error.exception).endswith("展開した採取条件と一致しません。" + expected),
                        error.exception)

    def test_missing_guard(self):
        self.check_difference("gated_low", {"q": 0}, "計画に不足（en=1）")

    def test_extra_guard(self):
        self.check_difference("inverse_high", {"q": 0, "en": 1}, "計画に余分（en=1）")

    def test_inverted_port(self):
        self.check_difference("inverse_high", {"q": 1}, "値の違い（q は計画 1、展開後 0）")

    @unittest.skipUnless(example.TOOLS, "未実施: FORK と NATIVE が必要です")
    def test_report_both_errors_for_one_bin_before_search(self):
        self.change("gated_low", {"en": 0})
        run = self.run_unr("analyze", example.PLAN, "--rerun-baseline", "--out", "out/scan")
        self.assert_rejected(run, 2, "bin_search.conditions.gated_low", "採取条件",
                             "計画に不足（q=0）", "値の違い（en は計画 0、展開後 1）")
