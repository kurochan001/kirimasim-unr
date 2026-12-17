"""Native signal tables and raw bits (formal-tests 0.3 draft, section 2)."""

import os
from pathlib import Path
import tempfile
import unittest

from support import AnalyzeCase
from kirimasim_unr import backends, replay
from kirimasim_unr.plan import FormalInput

SCALAR = dict(width=1, signed=False, left=0, right=0)
VECTOR = dict(width=4, signed=True, left=-2, right=1)
SIGNALS = {"en": SCALAR, "q": VECTOR}


def input_named_dut():
    inputs = (FormalInput("dut", 2), FormalInput("unr_input_dut", 1))
    trace = [{"dut": "01", "unr_input_dut": 1}, {"dut": "11", "unr_input_dut": 0}]
    signals = {"dut": dict(SCALAR, width=2, left=1), "unr_input_dut": SCALAR}
    return replay.witness_from_trace(trace, 1, inputs, signals)


class Vectors(unittest.TestCase):
    def test_input_driver_avoids_instance_and_other_inputs(self):
        witness = input_named_dut()
        text = replay.testbench("tb", "unit0", "clk", witness, 2, "test")
        self.assertIn(".dut(unr_input_dut_), .unr_input_dut(unr_input_dut)", text)
        self.assertIn("unr_input_dut_ = 2'b11;", text)
        self.assertIn("unr_input_dut = 1'b0;", text)

    @unittest.skipUnless(os.access(os.environ.get("KIRIMASIM", ""), os.X_OK), "KIRIMASIM を指定")
    def test_port_named_dut_keeps_its_waveform_and_coverage_path(self):
        source = """module unit0(input logic clk, input logic [1:0] dut, input logic unr_input_dut);
  cp: cover property (@(posedge clk) dut == 2'b11 && !unr_input_dut);
endmodule
"""
        ctx = replay.ReplayContext(Path(os.environ["KIRIMASIM"]), source.encode(), source, "unit0",
                                   "clk", frozenset(), frozenset(), "test")
        witness = input_named_dut()
        with tempfile.TemporaryDirectory() as root:
            result = replay.replay_witness(ctx, witness, "cp", 2, 3, Path(root) / "replay")
        self.assertEqual([row["values"] for row in result["states"]], witness.rows)
        self.assertEqual([row["successes"] for row in result["reach_time"]["counts"]], [0, 1])

    def test_raw_bits_in_declaration_order(self) -> None:
        trace = [{"en": 1, "q": "0010"}, {"q": "1010", "en": 0}]
        self.assertIsNone(backends.check_signals(SIGNALS))
        self.assertIsNone(backends._check_trace(trace, 1, SIGNALS))
        witness = replay.witness_from_trace(trace, 1, (FormalInput("q", 4),), SIGNALS)
        self.assertEqual(witness.signals, [("en", 1), ("q", 4)])
        text = replay.testbench("tb", "top", "clk", witness, 2, "test")
        self.assertIn("q = 4'b0010;", text)
        self.assertIn("q = 4'b1010;", text)

    def test_bad_signal_metadata(self) -> None:
        for change in (dict(signed=0), dict(left=True), dict(right=0), dict(width=0),
                       dict(width=True), dict(kind="clock"), dict(kind="input")):
            with self.subTest(change):
                self.assertIsNotNone(backends.check_signals({"en": SCALAR, "q": VECTOR | change}))
        for signals in (None, [], {"q": {}}, {"a.b": VECTOR}):
            self.assertIsNotNone(backends.check_signals(signals))

    def test_bad_samples(self) -> None:
        for value in (0, True, 4, "100", "01001", "000x", "000z", "-011", "0b11", ["0001"]):
            with self.subTest(value):
                self.assertIsNotNone(backends._check_trace([dict(q=value, en=0)], 0, SIGNALS))
        for row in (dict(q="1001"), dict(q="1001", en=1, other=0), dict(q="1001", en="1")):
            self.assertIsNotNone(backends._check_trace([row], 0, SIGNALS))
        self.assertIsNotNone(backends._check_trace([dict(q="0001")], 0))

    def test_timing_directives_in_comments_and_strings(self) -> None:
        witness = replay.Witness(0, [], [{}], [])
        for dut in ('// `timescale 1ns/1ps', '/* timeunit 1ns; */', '$display("timeprecision");'):
            self.assertNotIn("`timescale", replay.testbench("tb", "top", "clk", witness, 1, "v", dut))


class SignalInventory(AnalyzeCase):
    backends = ("native",)

    def test_wrong_role_without_a_witness(self) -> None:
        self.set_formal(depth=2)
        self.native_scenario(report_patch={"signals": {"en": SCALAR | {"kind": "state"}}})
        docs = self.assert_analyzed(self.analyze(), 2)
        self.assertEqual(set(self.verdicts(docs).values()), {("MAPPING_ERROR", "FORMAL_INPUTS_MISMATCH")})

    def test_unknown_vector_is_not_a_hit(self) -> None:
        self.native_scenario(report_patch={"signals": SIGNALS},
                             property_patch={"cp_10": {"trace": [{"en": 0, "q": "x010"}] * 3}})
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(set(self.verdicts(docs).values()), {("ERROR", "REPORT_INVALID")})
