"""What read_btor2 says about the states a proof depends on (spec PR-02, issue #6)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from kirimasim_unr.certificates import Btor2Model, ModelError, read_btor2

# As InFormal writes the DUT of issue #6: informal_past_0 (17) is read by the assertion's nodes (21, 33) only.
MODEL = """\
1 sort bitvec 1
2 const 1 0
3 input 1 dut.clk
4 input 1 dut.rst_n
5 input 1 dut.set
6 state 1 dut.a
7 state 1 dut.b
8 state 1 dut.started
10 not 1 4
11 ite 1 10 2 5
16 and 1 4 5
17 state 1 informal_past_0
21 and 1 8 17
24 neq 1 6 7
25 and 1 8 24
27 init 1 8 2
30 or 1 8 10
31 constraint 30 dut.am_reset
32 not 1 6
33 and 1 21 32
38 bad 25 dut.cp_differ
41 next 1 17 16
42 next 1 6 11
43 next 1 7 11
44 next 1 8 4
"""


class Unrelated(unittest.TestCase):
    def read(self, *changes: tuple[str, str], extra: str = "") -> Btor2Model:
        text = MODEL
        for old, new in changes:
            self.assertEqual(text.count(old), 1, old)
            text = text.replace(old, new)
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "prop_1.btor2"
            path.write_text(text + extra, encoding="utf-8")
            model = read_btor2(path)
        self.assertLessEqual(set(model.unrelated), set(model.uninitialized))
        return model

    def unrelated(self, *changes: tuple[str, str], extra: str = "") -> tuple[str, ...]:
        """InFormal's registers that the proof does not depend on."""
        return tuple(n for n in self.read(*changes, extra=extra).unrelated if n.startswith("informal_past_"))

    def test_only_an_assertion_reads_it(self) -> None:
        self.assertEqual(self.read().unrelated, ("informal_past_0",))
        self.assertEqual(self.read().uninitialized, ("dut.a", "dut.b", "informal_past_0"))
        # The reader names every such state; proof.py takes only InFormal's own from them.
        self.assertEqual(self.read(("38 bad 25 ", "38 bad 8 ")).unrelated, ("dut.a", "dut.b", "informal_past_0"))

    def test_read_by_the_cover_or_an_assumption(self) -> None:
        for name, change in {
            "bad": ("38 bad 25 ", "38 bad 33 "),
            "constraint": ("31 constraint 30 ", "31 constraint 21 "),
            "bad itself": ("38 bad 25 ", "38 bad 17 "),
            "negated": ("25 and 1 8 24", "25 and 1 8 -17"),
            "last operand": ("25 and 1 8 24", "25 ite 1 8 24 17"),
            "named node": ("25 and 1 8 24", "25 and 1 24 17 dut.w"),
        }.items():
            with self.subTest(name=name):
                self.assertEqual(self.unrelated(change), ())

    def test_through_other_states(self) -> None:
        # At a later clock, or at the first one: a state that the cover reads takes the register's value.
        self.assertEqual(self.unrelated(("42 next 1 6 11", "42 next 1 6 17")), ())
        self.assertEqual(self.unrelated(("27 init 1 8 2", "27 init 1 8 17")), ())
        # Through a second register that nothing else reads.
        two = "50 state 1 informal_past_1\n51 next 1 50 17\n"
        self.assertEqual(self.unrelated(extra=two), ("informal_past_0", "informal_past_1"))
        self.assertEqual(self.unrelated(("42 next 1 6 11", "42 next 1 6 50"), extra=two), ())
        # A negated operand is followed like any other.
        self.assertEqual(self.unrelated(("25 and 1 8 24", "25 and 1 8 -24")), ("informal_past_0",))
        # What the register reads does not matter.
        self.assertEqual(self.unrelated(("41 next 1 17 16", "41 next 1 17 6")), ("informal_past_0",))

    def test_numbers_that_are_not_nodes(self) -> None:
        # The bounds of a slice and a constant's value are no operands, though 17 is a node too.
        for name, change in {"slice": ("25 and 1 8 24", "25 slice 1 24 17 17"),
                             "uext": ("25 and 1 8 24", "25 uext 1 24 17"),
                             "constd": ("25 and 1 8 24", "25 constd 1 17")}.items():
            with self.subTest(name=name):
                self.assertIn("informal_past_0", self.unrelated(change))
        self.assertEqual(self.unrelated(("25 and 1 8 24", "25 slice 1 17 0 0")), ())

    def test_a_model_that_cannot_be_followed(self) -> None:
        # A node that is not defined: every state may matter.
        for change in (("25 and 1 8 24", "25 and 1 8 99"), ("42 next 1 6 11", "42 next 1 6 99")):
            self.assertEqual(self.read(change).unrelated, ())

    def test_one_name_for_two_states(self) -> None:
        same = "50 state 1 informal_past_0\n"
        self.assertEqual(self.unrelated(extra=same), ("informal_past_0", "informal_past_0"))
        self.assertEqual(self.unrelated(("25 and 1 8 24", "25 and 1 8 50"), extra=same), ())

    def test_a_next_without_a_value(self) -> None:
        with self.assertRaisesRegex(ModelError, "next の形"):
            self.unrelated(("42 next 1 6 11", "42 next 1 6"))


if __name__ == "__main__":
    unittest.main()
