"""U1c: multi-bit values and the free initial state that a reset overwrites.

The acceptance part uses the fakes of tests/fakes: the fake simulator shows
an x at sample 0 the way a reset-initialised register does in kirimasim (the
``flip`` scenario), so the rule of spec BMC-02 for sample 0 can be tested
without the L1 circuits. The unit part checks the bit-by-bit comparison and
the VCD reading of vector ranges.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest

from support import AnalyzeCase
from kirimasim_unr import replay, vcd
from kirimasim_unr.plan import FormalInput

REACHED = ("REACHABLE", "WITNESS_REPLAYED")
NEEDS_INITIAL = ("INCONCLUSIVE", "WITNESS_NEEDS_INITIAL_STATE")
X_AT_ZERO = [{"sample": 0, "signal": "hi", "value": "x"}, {"sample": 0, "signal": "lo", "value": "x"}]


class InitialStateOverwritten(AnalyzeCase):
    def check(self) -> dict:
        docs = self.assert_analyzed(self.analyze(), 4)
        return docs

    def test_x_at_sample_zero_only(self) -> None:
        # As with a reset: the free value is gone after the first edge, and the rest matches.
        self.set_formal(depth=3)
        self.sim_scenario(flip=X_AT_ZERO)
        docs = self.check()
        self.assertEqual(self.verdicts(docs)["state_10"], REACHED)
        record = docs["report"]["results"][0]["backends"]["informal"]
        check = json.loads((self.out() / record["check"] / "check.json").read_text(encoding="utf-8"))
        self.assertEqual(check["initial_unknown"], ["hi", "lo"])
        self.assertEqual(check["states"][0]["values"], {"en": "1", "hi": "x", "lo": "x"})

    def test_later_difference_after_x(self) -> None:
        self.set_formal(depth=3)
        self.sim_scenario(flip=X_AT_ZERO + [{"sample": 1, "signal": "lo", "value": "0"}])
        docs = self.check()
        self.assertEqual(self.verdicts(docs)["state_10"], NEEDS_INITIAL)
        self.assertIn("サンプル 1 で lo", docs["report"]["results"][0]["message"])

    def test_later_x_after_x(self) -> None:
        self.set_formal(depth=3)
        self.sim_scenario(flip=X_AT_ZERO + [{"sample": 2, "signal": "hi", "value": "x"}])
        docs = self.check()
        self.assertEqual(self.verdicts(docs)["state_10"], NEEDS_INITIAL)

    def test_reach_time_after_x(self) -> None:
        self.set_formal(depth=3)
        self.sim_scenario(flip=X_AT_ZERO, successes_by_edges={"3": {"cp_10": 0}})
        docs = self.check()
        self.assertEqual(self.verdicts(docs)["state_10"], NEEDS_INITIAL)

    def test_difference_without_x_is_an_error(self) -> None:
        self.set_formal(depth=3)
        self.sim_scenario(flip=[{"sample": 1, "signal": "lo", "value": "0"}])
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(self.verdicts(docs)["state_10"], ("ERROR", "REPLAY_MISMATCH"))


@unittest.skipUnless(os.access(os.environ.get("KIRIMASIM", ""), os.X_OK), "KIRIMASIM を指定")
class InitialAssumption(unittest.TestCase):
    def classify(self, expr, n="10"):
        source = f"""module m(input logic clk, rst_n);
  logic [1:0] n;
  logic started = 0;
  always_ff @(posedge clk) begin started <= 1; n <= 0; end
  am_first: assume property (@(posedge clk) !started |-> {expr});
  cp: cover property (@(posedge clk) rst_n && n == 2'd2);
endmodule
"""
        ctx = replay.ReplayContext(Path(os.environ["KIRIMASIM"]), source.encode(), source, "m", "clk",
                                   frozenset(), frozenset({"am_first"}), "test")
        witness = replay.Witness(0, [("rst_n", 1), ("n", 2), ("started", 1)],
                                 [{"rst_n": "1", "n": n, "started": "0"}], [FormalInput("rst_n", 1)])
        with tempfile.TemporaryDirectory() as root, self.assertRaises(replay.Finding) as caught:
            replay.replay_witness(ctx, witness, "cp", 6, 3, Path(root) / "run")
        return caught.exception

    def test_x_in_the_consequent(self):
        finding = self.classify("!rst_n || n <= 2'd2")
        self.assertEqual((finding.verdict, finding.reason), NEEDS_INITIAL)
        self.assertEqual(finding.exit_code, 4)
        self.assertIn(" n ", finding.message)
        self.assertIn("am_first", finding.message)

    def test_unrelated_masked_and_false_even_in_witness(self):
        for expr, n in (("!rst_n", "10"), ("!rst_n && n <= 2'd2", "10"), ("n <= 2'd2", "11")):
            with self.subTest(expr, n=n):
                finding = self.classify(expr, n)
                self.assertEqual((finding.reason, finding.exit_code), ("WITNESS_VIOLATES_ASSUMPTION", 3))


class CompareBits(unittest.TestCase):
    def test_cases(self) -> None:
        cases = [
            ("0101", "0101", "same"),
            ("0x01", "0101", "unknown"),
            ("z101", "0101", "unknown"),
            ("1x01", "0101", "differ"),   # A definite difference wins over x elsewhere.
            ("0111", "0101", "differ"),
            (None, "0", "unknown"),
            ("01", "001", "differ"),
        ]
        for got, want, expected in cases:
            with self.subTest(got=got, want=want):
                self.assertEqual(replay.compare_bits(got, want), expected)


HEADER = """$timescale 1ns $end
$scope module top $end
$var reg 8 ! a [7:0] $end
$var reg 4 " b [0:3] $end
$var wire 1 # c [2] $end
$var reg 8 $ d [3:0] $end
$upscope $end
$enddefinitions $end
#0
b101 !
b1 "
1#
bx $
"""


class VectorRanges(unittest.TestCase):
    def test_whole_width_range_is_not_part_of_the_name(self) -> None:
        dump = vcd.parse(HEADER)
        names = {v.name: (v.width, v.range) for v in dump.scope_vars(("top",))}
        self.assertEqual(names, {"a": (8, "[7:0]"), "b": (4, "[0:3]"), "c[2]": (1, ""), "d[3:0]": (8, "")})

    def test_vector_values_are_extended(self) -> None:
        dump = vcd.parse(HEADER)
        codes = {v.name: v.code for v in dump.vars}
        self.assertEqual(dump.value_at(codes["a"], 0), "00000101")
        self.assertEqual(dump.value_at(codes["b"], 0), "0001")
        self.assertEqual(dump.value_at(codes["d[3:0]"], 0), "xxxxxxxx")


if __name__ == "__main__":
    unittest.main()
