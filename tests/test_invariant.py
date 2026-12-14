"""The display of a certificate's invariant over RTL names (kirimasim_unr.invariant).

The circuits are written by hand in ASCII AIGER; the real certificates of
examples L0 and L1 are read in test_example_proof.py.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from kirimasim_unr import invariant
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
            return invariant.describe(btor2, root / "model.aig", root / "cert.aig", "fsm")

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


if __name__ == "__main__":
    unittest.main()
