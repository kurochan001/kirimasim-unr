"""Unit tests of the U1a helpers: the VCD reader and the text checks of the DUT."""

from __future__ import annotations

import unittest

from fakes.fake_fork import fsm_witness_vcd
from support import EXAMPLE

from kirimasim_unr import screen, vcd
from kirimasim_unr.analyze import combine

FSM = (EXAMPLE / "fsm.sv").read_text(encoding="utf-8")


class Vcd(unittest.TestCase):
    def test_fork_witness(self) -> None:
        dump = vcd.parse(fsm_witness_vcd())
        self.assertEqual(dump.end_time, 30)
        self.assertEqual(dump.comments, ["informal trace of fsm.cp_10: 3 cycles"])
        names = [(v.name, v.kind) for v in dump.scope_vars(("fsm",))]
        self.assertEqual(names, [("clk", "wire"), ("clk", "reg"), ("en", "reg"), ("hi", "reg"), ("lo", "reg")])
        lo = next(v for v in dump.scope_vars(("fsm",)) if v.name == "lo")
        self.assertEqual([dump.value_at(lo.code, t) for t in (0, 10, 20)], ["0", "1", "0"])
        self.assertEqual(dump.value_before(lo.code, 10), "0")
        flag = dump.scope_vars(("informal",))[0]
        self.assertEqual(flag.name, "fsm.cp_10")
        self.assertEqual(dump.change_times(flag.code), [0, 20])

    def test_vectors_are_extended(self) -> None:
        text = ("$scope module t $end\n$var reg 4 ! v $end\n$upscope $end\n$enddefinitions $end\n"
                "#0\nb1 !\n#5\nbx1 !\n")
        dump = vcd.parse(text)
        code = dump.scope_vars(("t",))[0].code
        self.assertEqual(dump.value_at(code, 0), "0001")
        self.assertEqual(dump.value_at(code, 5), "xxx1")

    def test_broken_files(self) -> None:
        for text in ("$var reg 1 ! v $end\n#0\n1?\n",
                     "$scope module t $end\n$var real 64 ! r $end\n$upscope $end\n",
                     "$scope module t $end\n$var reg 1 ! v $end\n$upscope $end\n#5\n#3\n"):
            with self.subTest(text=text), self.assertRaises(vcd.VcdError):
                vcd.parse(text)


class Screen(unittest.TestCase):
    def test_example_covers(self) -> None:
        self.assertTrue(screen.check_cover(FSM, 12, 3, "cp_10", "clk").single_sample)
        self.assertTrue(screen.check_cover(FSM, 13, 3, "cp_11", "clk").single_sample)

    def test_refused_covers(self) -> None:
        cases = {
            "cp: cover property (@(posedge clk) a ##1 b);": "COVER_NOT_SINGLE_SAMPLE",
            "cp: cover property (@(posedge clk) $past(a));": "COVER_NOT_SINGLE_SAMPLE",
            "cp: cover property (@(posedge clk) disable iff (r) a);": "COVER_NOT_SINGLE_SAMPLE",
            "cp: cover property (@(posedge clk) a |-> b);": "COVER_NOT_SINGLE_SAMPLE",
            "cp: cover property (@(negedge clk) a);": "COVER_NOT_SINGLE_SAMPLE",
            "cp: cover property (@(posedge clk2) a);": "CLOCK_NOT_SUPPORTED",
            "cp: cover property (@(posedge clk) s);\nsequence s; a ##1 b; endsequence": "COVER_NOT_SINGLE_SAMPLE",
        }
        for text, reason in cases.items():
            with self.subTest(text=text):
                check = screen.check_cover(text, 1, 1, "cp", "clk")
                self.assertFalse(check.single_sample)
                self.assertEqual(check.reason, reason)

    def test_comments_do_not_count(self) -> None:
        text = "cp: cover property (@(posedge clk) /* ##1 */ a // |->\n);"
        self.assertTrue(screen.check_cover(text, 1, 1, "cp", "clk").single_sample)

    def test_wrong_position(self) -> None:
        self.assertFalse(screen.check_cover(FSM, 12, 4, "cp_10", "clk").single_sample)
        self.assertFalse(screen.check_cover(FSM, 99, 1, "cp_10", "clk").single_sample)
        self.assertFalse(screen.check_cover(FSM, 13, 3, "cp_10", "clk").single_sample)

    def test_clocks(self) -> None:
        self.assertIsNone(screen.check_clocks(FSM, "clk"))
        self.assertIsNotNone(screen.check_clocks(FSM.replace("posedge clk)", "posedge clk or negedge rst)", 1), "clk"))
        self.assertIsNotNone(screen.check_clocks(FSM + "always @(posedge clk2) x <= 1;", "clk"))
        self.assertIsNone(screen.check_clocks(FSM + "// always @(posedge clk2)", "clk"))

    def test_assertion_label(self) -> None:
        text = "x\n  a1: assert property (@(posedge clk) p);\n  m1: assume property (q); a2: assert property (r);\n"
        self.assertEqual(screen.assertion_label(text, 2), ("a1", "assert"))
        self.assertIsNone(screen.assertion_label(text, 3), "1行に2つのアサーションを区別できません")
        self.assertIsNone(screen.assertion_label(text, 1))
        self.assertIsNone(screen.assertion_label(text, 9))


class ExitCodes(unittest.TestCase):
    def test_priority(self) -> None:
        self.assertEqual(combine([]), 0)
        self.assertEqual(combine([0, 4]), 4)
        self.assertEqual(combine([4, 2]), 2)
        self.assertEqual(combine([2, 3, 4]), 3)


if __name__ == "__main__":
    unittest.main()
