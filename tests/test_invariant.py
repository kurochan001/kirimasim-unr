"""The display of a certificate's invariant over RTL names (kirimasim_unr.invariant).

The circuits are written by hand in ASCII AIGER; the real certificates of
examples L0 and L1 are read in test_example_proof.py.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from kirimasim_unr import invariant, simcheck
from kirimasim_unr.certificates import Btor2Model

# The bit-level model of example L0: inputs clk, en; latches hi, lo.
MODEL = b"aag 4 2 2 0 0 1\n2\n4\n6 6\n8 8\n6\n"
L0 = Btor2Model(input_bits=2, state_bits=2, bad=("fsm.cp_11",), constraints=(),
                states=(("fsm.hi", 1), ("fsm.lo", 1)), inputs=(("fsm.clk", 1), ("fsm.en", 1)))


class Describe(unittest.TestCase):
    def describe(self, cert: bytes, model: bytes = MODEL, btor2: Btor2Model = L0) -> dict | None:
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "model.aig").write_bytes(model)
            (root / "cert.aig").write_bytes(cert)
            loaded = invariant.load(btor2, root / "model.aig", root / "cert.aig", "fsm")
            return invariant.describe(loaded) if loaded is not None else None

    def test_and_of_two_latches(self) -> None:
        # Like the real L0 certificate: latches l0 = hi, l1 = lo, bad = l0 & l1.
        cert = b"aag 3 0 2 0 1 1\n2 2\n4 4\n6\n6 2 4\nl0 = 6\nl1 = 8\nc\nWITNESS\n"
        shown = self.describe(cert)
        assert shown is not None
        self.assertEqual(shown["bad"], "hi & lo")
        self.assertEqual(shown["constraints"], [])
        self.assertIn("F7", shown["note"])

    def test_or_and_negation(self) -> None:
        # bad = !(!hi & !(lo & !en)) = hi | (lo & !en); constraint = !(en & hi).
        cert = (b"aag 6 1 2 0 3 1 1\n2\n4 4\n6 6\n13\n9\n"
                b"8 2 4\n10 6 3\n12 5 11\ni0 = 4\nl0 = 6\nl1 = 8\n")
        shown = self.describe(cert)
        assert shown is not None
        self.assertEqual(shown["bad"], "hi | (lo & !en)")
        self.assertEqual(shown["constraints"], ["!(en & hi)"])

    def test_multi_bit_state_and_new_latch(self) -> None:
        # A two-bit state is named bit by bit, least significant first; a latch of
        # the certificate's own has no name in the model.
        model = b"aag 3 0 3 0 0 1\n2 2\n4 4\n6 6\n2\n"
        btor2 = Btor2Model(input_bits=0, state_bits=3, bad=("fsm.c",), constraints=(),
                           states=(("fsm.state", 2), ("fsm.f", 1)), inputs=())
        cert = b"aag 4 0 3 0 1 1\n2 2\n4 4\n6 6\n8\n8 3 7\nl0 = 4\nl1 = 6\nl2 = 9\n"
        shown = self.describe(cert, model, btor2)
        assert shown is not None
        self.assertEqual(shown["bad"], "!state[1] & !証明書のラッチ2")

    def test_binary_aiger(self) -> None:
        # The real L0 certificate as Certifaiger reads it (binary AIGER, deltas 2 and 2 for 6 = 4 & 2).
        cert = b"aig 3 0 2 0 1 1\n2\n4\n6\n\x02\x02l0 = 6\nl1 = 8\nc\n"
        shown = self.describe(cert)
        assert shown is not None
        self.assertEqual(shown["bad"], "lo & hi")

    def test_unreadable_files_give_nothing(self) -> None:
        cases = {
            "not AIGER": b"label=cp_11\n",
            "short line": b"aag 3 0 2 0 1 1\n2 2\n4\n",
            "cut AND": b"aig 3 0 2 0 1 1\n2\n4\n6\n\x82",
            "empty": b"",
        }
        for name, cert in cases.items():
            with self.subTest(name):
                self.assertIsNone(self.describe(cert))
        with self.subTest("model with other counts"):
            self.assertIsNone(self.describe(b"aag 3 0 2 0 1 1\n2 2\n4 4\n6\n6 2 4\n", b"aag 1 0 1 0 0 1\n2 2\n2\n"))

    def test_large_circuits_are_cut(self) -> None:
        # A chain of 3000 ANDs: the text ends with "…" instead of growing or recursing without end.
        n = 3000
        rows = [f"{2 * (i + 2)} {2 * (i + 1)} 2" for i in range(n)]
        cert = (f"aag {n + 1} 0 1 0 {n} 1\n2 2\n{2 * (n + 1)}\n" + "\n".join(rows) + "\nl0 = 6\n").encode()
        shown = self.describe(cert)
        assert shown is not None
        self.assertTrue(shown["bad"].endswith("…"), shown["bad"][-40:])
        self.assertLessEqual(len(shown["bad"]), invariant.LIMIT + 1)



# A model with input clk and en, a two-bit state s and a constraint !en: s is s[0] (lit 6), s[1] (lit 8).
TWO_BIT = b"aag 4 2 2 0 0 0 1\n2\n4\n6 6\n8 8\n5\n"
TWO_BIT_BTOR2 = Btor2Model(input_bits=2, state_bits=2, bad=("m.c",), constraints=("m.a",),
                           states=(("m.s", 2),), inputs=(("m.clk", 1), ("m.en", 1)))
# bad = s[1] & !s[0], that is s == 2.
S_IS_2 = b"aag 3 0 2 0 1 1\n2 2\n4 4\n6\n6 4 3\nl0 = 6\nl1 = 8\n"


def vcd_text(s_var: str, changes: list[str]) -> str:
    head = ["$timescale 1 ns $end", "$scope module tb $end", "$scope module dut $end",
            "$var wire 1 ! clk $end", "$var wire 1 \" en $end", s_var, "$upscope $end", "$upscope $end",
            "$enddefinitions $end"]
    return "\n".join(head + changes) + "\n"


class Simulation(unittest.TestCase):
    def check(self, s_var: str, changes: list[str]) -> dict:
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "model.aig").write_bytes(TWO_BIT)
            (root / "cert.aig").write_bytes(S_IS_2)
            certificate = invariant.load(TWO_BIT_BTOR2, root / "model.aig", root / "cert.aig", "m")
            (root / "wave.vcd").write_text(vcd_text(s_var, changes), encoding="utf-8")
            wave = simcheck.load_wave(root, "wave.vcd", ("tb", "dut"))
        assert certificate is not None and wave is not None
        return simcheck.check(certificate, [wave], "clk")

    def test_most_significant_bit_first(self) -> None:
        # s is 1, then 2 before the second edge: bit 1 is the first character of b10.
        record = self.check("$var reg 2 # s [1:0] $end",
                            ["#0", "0!", "0\"", "b01 #", "#5", "1!", "b10 #", "#10", "0!", "#15", "1!"])
        self.assertEqual(record["state"], "VIOLATED")
        self.assertEqual(record["waves"][0]["violations"], [1])
        self.assertEqual(record["waves"][0]["edges"], 2)

    def test_edges_from_x(self) -> None:
        # x to 1 is a rising edge; 1 to 0 and 0 to 0 are not.
        record = self.check("$var reg 2 # s [1:0] $end",
                            ["#0", "x!", "0\"", "b00 #", "#5", "1!", "#10", "0!", "#15", "1!"])
        self.assertEqual(record["state"], "CONSISTENT")
        self.assertEqual((record["waves"][0]["edges"], record["waves"][0]["checked"]), (2, 2))

    def test_x_in_the_state(self) -> None:
        record = self.check("$var reg 2 # s [1:0] $end", ["#0", "0!", "0\"", "bx0 #", "#5", "1!"])
        self.assertEqual(record["state"], "UNDETERMINED")
        self.assertEqual(record["waves"][0]["undetermined"], [0])

    def test_ascending_range_and_missing_names_are_unknown(self) -> None:
        for s_var in ("$var reg 2 # s [0:1] $end", "$var reg 2 # t [1:0] $end", "$var reg 3 # s [2:0] $end"):
            with self.subTest(s_var):
                record = self.check(s_var, ["#0", "0!", "0\"", "b10 #", "#5", "1!"])
                self.assertEqual(record["state"], "UNDETERMINED")
                self.assertEqual(record["waves"][0]["missing"], ["s"])

    def test_outside_the_constraint(self) -> None:
        # en = 1 breaks the constraint !en: that clock and the later ones are not checked.
        record = self.check("$var reg 2 # s [1:0] $end",
                            ["#0", "0!", "0\"", "b00 #", "#5", "1!", "#8", "1\"", "b10 #", "#10", "0!", "#15", "1!"])
        wave = record["waves"][0]
        self.assertEqual((wave["left_scope"], wave["checked"], wave["violations"]), (1, 1, []))
        self.assertEqual(record["state"], "CONSISTENT")

    def test_no_clock_or_no_wave(self) -> None:
        self.assertEqual(simcheck.check(None, [], "clk")["state"], "NOT_RUN")  # type: ignore[arg-type]
        record = self.check("$var reg 2 # s [1:0] $end", ["#0", "0!", "0\"", "b00 #"])
        self.assertEqual(record["state"], "NOT_RUN")

if __name__ == "__main__":
    unittest.main()
