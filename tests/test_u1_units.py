"""Unit tests of the U1a helpers: the VCD reader and the text checks of the DUT."""

from __future__ import annotations

import unittest
from pathlib import Path

from fakes.fake_fork import fsm_witness_vcd
from support import EXAMPLE

from kirimasim_unr import replay, screen, vcd
from kirimasim_unr.analyze import combine

TOP = "fsm"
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
        self.assertTrue(screen.check_cover(FSM, 12, 3, "cp_10", "clk", TOP).single_sample)
        self.assertTrue(screen.check_cover(FSM, 13, 3, "cp_11", "clk", TOP).single_sample)

    def test_refused_covers(self) -> None:
        cases = {
            "cp: cover property (@(posedge clk) a ##1 b);": "COVER_NOT_SINGLE_SAMPLE",
            "cp: cover property (@(posedge clk) $past(a));": "COVER_NOT_SINGLE_SAMPLE",
            "cp: cover property (@(posedge clk) disable iff (r) a);": "COVER_NOT_SINGLE_SAMPLE",
            "cp: cover property (@(posedge clk) a |-> b);": "COVER_NOT_SINGLE_SAMPLE",
            "cp: cover property (@(negedge clk) a);": "COVER_NOT_SINGLE_SAMPLE",
            "cp: cover property (@(posedge clk2) a);": "CLOCK_NOT_SUPPORTED",
            "cp: cover property (@(posedge clk) s);\nsequence s; a ##1 b; endsequence": "COVER_NOT_SINGLE_SAMPLE",
            "cp: cover property (@(posedge clk) a #-# b);": "COVER_NOT_SINGLE_SAMPLE",
            "cp: cover property (@(posedge clk) a #=# b);": "COVER_NOT_SINGLE_SAMPLE",
            "cp: cover property (@(posedge clk) a[+]);": "COVER_NOT_SINGLE_SAMPLE",
            "cp: cover property (@(posedge clk) a [ *2]);": "COVER_NOT_SINGLE_SAMPLE",
            "cp: cover property (@(posedge clk) a [ ->1]);": "COVER_NOT_SINGLE_SAMPLE",
        }
        for text, reason in cases.items():
            with self.subTest(text=text):
                check = screen.check_cover(text, 1, 1, "cp", "clk", TOP)
                self.assertFalse(check.single_sample)
                self.assertEqual(check.reason, reason)

    def test_definitions_behind_the_condition(self) -> None:
        cover = "cp: cover property (@(posedge clk) {});\n"
        cases = {
            "macro": ("`SEEN", "`define SEEN $past(a)\n", "`SEEN の定義に $past"),
            "macro through a macro": ("`OUTER(a)", "`define INNER(x) (x ##1 b)\n`define OUTER(x) \\\n  `INNER(x)\n",
                                      "`INNER の定義に ##"),
            "one of two definitions": ("`P", "`ifdef X\n`define P a\n`else\n`define P $rose(a)\n`endif\n", "$rose"),
            "let": ("seen(a)", "let seen(x) = $past(x);\n", "seen の定義に $past"),
            "let of a let": ("outer", "let inner = $fell(a);\nlet outer = inner && b;\n", "inner の定義に $fell"),
            "sequence in a macro": ("`S", "`define S s\nsequence s; a ##1 b; endsequence\n", "名前付きの sequence"),
            "unknown macro": ("state == `IDLE", "", "`IDLE の定義が DUT のファイルになく"),
        }
        for name, (condition, definitions, needle) in cases.items():
            with self.subTest(name):
                check = screen.check_cover(cover.format(condition) + definitions, 1, 1, "cp", "clk", TOP)
                self.assertFalse(check.single_sample)
                self.assertEqual(check.reason, "COVER_NOT_SINGLE_SAMPLE")
                self.assertIn(needle, check.message)
        for condition, definitions in (("state == `IDLE", "`define IDLE 2'd0 // not ##1\n"),
                                       ("full(n)", "let full(x) = x == 4'd8;\n`define UNUSED a ##1 b\n"),
                                       ("a[+1]", "")):
            with self.subTest(condition):
                check = screen.check_cover(cover.format(condition) + definitions, 1, 1, "cp", "clk", TOP)
                self.assertTrue(check.single_sample, check.message)

    def test_column_in_bytes(self) -> None:
        # kirimasim counts columns in UTF-8 bytes (its issue #279): 日本語 takes nine of them.
        text = "/* 日本語 */ cp: cover property (@(posedge clk) a);"
        self.assertTrue(screen.check_cover(text, 1, 17, "cp", "clk", TOP).single_sample)
        for column in (5, 11, 100):  # Inside a character, the column in characters, past the line.
            self.assertFalse(screen.check_cover(text, 1, column, "cp", "clk", TOP).single_sample, column)

    def test_comments_do_not_count(self) -> None:
        text = "cp: cover property (@(posedge clk) /* ##1 */ a // |->\n);"
        self.assertTrue(screen.check_cover(text, 1, 1, "cp", "clk", TOP).single_sample)

    def test_wrong_position(self) -> None:
        self.assertFalse(screen.check_cover(FSM, 12, 4, "cp_10", "clk", TOP).single_sample)
        self.assertFalse(screen.check_cover(FSM, 99, 1, "cp_10", "clk", TOP).single_sample)
        self.assertFalse(screen.check_cover(FSM, 13, 3, "cp_10", "clk", TOP).single_sample)

    def test_clocks(self) -> None:
        self.assertIsNone(screen.check_clocks(FSM, "clk"))
        self.assertIsNotNone(screen.check_clocks(FSM.replace("posedge clk)", "posedge clk or negedge rst)", 1), "clk"))
        self.assertIsNotNone(screen.check_clocks(FSM + "always @(posedge clk2) x <= 1;", "clk"))
        self.assertIsNone(screen.check_clocks(FSM + "// always @(posedge clk2)", "clk"))

    def test_event_expressions(self) -> None:
        accepted = ("@(posedge clk)", "@( posedge (clk) )", "@(posedge clk iff (a or b))", "@*", "@(*)", "@(a or b)",
                    "@(posedge clk iff f(a, b), posedge clk)")
        refused = {
            "@(posedge clk or negedge (rst_n))": "negedge rst_n",
            "@(posedge clk iff (a or b), negedge rst_n)": "negedge rst_n",
            "@(posedge(clk2))": "posedge clk2",
            "@(posedge \\clk2 )": "posedge \\clk2",
            "@(posedge clk[0])": "posedge clk[0]",
            "@(posedge clk & en)": "posedge clk & en",
            "@(posedge `CLK)": "posedge `CLK",
            "@(clk)": "@(clk)",
            "@clk": "@(clk)",
            "@(a or clk)": "@(clk)",
        }
        for event in accepted:
            with self.subTest(event):
                self.assertIsNone(screen.check_clocks(f"always {event} q <= d;", "clk"))
        for event, needle in refused.items():
            with self.subTest(event):
                self.assertIn(needle, screen.check_clocks(f"always {event} q <= d;", "clk") or "")
        self.assertIsNone(screen.check_clocks('initial $display("negedge rst_n"); always @(posedge clk) q <= d;', "clk"))

    def test_assertion_label(self) -> None:
        text = "x\n  a1: assert property (@(posedge clk) p);\n  m1: assume property (q); a2: assert property (r);\n"
        self.assertEqual(screen.assertion_label(text, 2), ("a1", "assert"))
        self.assertIsNone(screen.assertion_label(text, 3), "1行に2つのアサーションを区別できません")
        self.assertIsNone(screen.assertion_label(text, 1))
        self.assertIsNone(screen.assertion_label(text, 9))
        self.assertIsNone(screen.assertion_label("a: assert property (ok) assume (b);", 1))


class ReplayFailures(unittest.TestCase):
    """The simulator's lines for failed assertions in a replay (the form of kirimasim caab657b)."""

    DUT = ("module m(input logic clk);\n"
           "  for (genvar i = 0; i < 2; i++) begin : slot\n"
           "    ap_low: assert property (@(posedge clk) a);\n"
           "    as_low: assume property (@(posedge clk) b);\n"
           "  end\n"
           "  ap_top: assert property (@(posedge clk) c);\n"
           "endmodule\n")

    def classify(self, *places: tuple[int, str], asserts: tuple[str, ...] = ("slot[1].ap_low", "ap_top"),
                 version: str = "0.7.4") -> list:
        context = replay.ReplayContext(Path("kirimasim"), b"", self.DUT, "m", "clk", frozenset(asserts),
                                       frozenset(), "test")
        run = replay.ReplayRun(2, Path("."), result={"tool": {"version": version}})
        stderr = "".join(f"dut.sv:{line}: error: Assertion failed [{scope} @ 15ns]\n" for line, scope in places)
        replay._classify_failures(context, run, stderr, len(places), "tb")
        return run.assert_failures

    def test_generate_scope(self) -> None:
        self.assertEqual(self.classify((3, "tb.dut.slot[1]"), (6, "tb.dut")),
                         [{"label": "slot[1].ap_low", "line": 3}, {"label": "ap_top", "line": 6}])

    def test_label_in_scope_since_075(self) -> None:
        for version in ("0.7.5", "0.7.10-dev", "0.8.0", "1.0.0+test"):
            with self.subTest(version):
                got = self.classify((3, "tb.dut.slot[1].ap_low"), (6, "tb.dut.ap_top"), version=version)
                self.assertEqual(got, [{"label": "slot[1].ap_low", "line": 3}, {"label": "ap_top", "line": 6}])
        with self.assertRaises(replay.Finding) as caught:
            self.classify((4, "tb.dut.slot[0].as_low"), version="0.7.5")
        self.assertEqual(caught.exception.reason, "WITNESS_VIOLATES_ASSUMPTION")
        self.assertIn("slot[0].as_low ", caught.exception.message)

    def test_same_instance_and_label(self) -> None:
        names = ("ap_top", "ap_top.ap_top")
        for version, scope in (("0.7.4", "tb.dut.ap_top"), ("0.7.5", "tb.dut.ap_top.ap_top")):
            self.assertEqual(self.classify((6, scope), version=version, asserts=names),
                             [{"label": "ap_top.ap_top", "line": 6}])
        for version, scope in (("0.7.5", "tb.dut"), ("0.7.5", "tb.dut.other"), ("unknown", "tb.dut.ap_top")):
            with self.subTest(version, scope=scope), self.assertRaises(replay.Finding) as caught:
                self.classify((6, scope), version=version, asserts=names)
            self.assertEqual(caught.exception.reason, "REPLAY_FAILED")

    def test_refused(self) -> None:
        cases = {
            (4, "tb.dut.slot[0]"): "WITNESS_VIOLATES_ASSUMPTION",
            (3, "tb.dut.slot[0]"): "REPLAY_FAILED",  # The checker did not report this one.
            (3, "tb.dut"): "REPLAY_FAILED",
            (6, "tb.other"): "REPLAY_FAILED",
            (6, "tb.dut2"): "REPLAY_FAILED",
        }
        for place, reason in cases.items():
            with self.subTest(place), self.assertRaises(replay.Finding) as caught:
                self.classify(place)
            self.assertEqual(caught.exception.reason, reason)


class ExitCodes(unittest.TestCase):
    def test_priority(self) -> None:
        self.assertEqual(combine([]), 0)
        self.assertEqual(combine([0, 4]), 4)
        self.assertEqual(combine([4, 2]), 2)
        self.assertEqual(combine([2, 3, 4]), 3)


if __name__ == "__main__":
    unittest.main()
