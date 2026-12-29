"""Native signal tables and raw bits (formal-tests 0.3 draft, section 2)."""

import json
import os
from pathlib import Path
import tempfile
import unittest

from common_rtl import SharedRTL
from support import AnalyzeCase
from kirimasim_unr import backends, replay, vcd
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
    def test_hierarchical_state(self):
        state = dict(SCALAR, kind="state")
        for path in ("u.q", "mem[0].data", "g[-1].u[2].q"):
            signals = {path: state}
            self.assertIsNone(backends.check_signals(signals, allow_memory=True))
            self.assertIsNone(backends._check_trace([{path: 1}], 0, signals))
            self.assertIsNone(backends._check_trace([{path: 1}], 0))  # Scalar trace without signals.
            self.assertIsNotNone(backends.check_signals(signals))  # Induction still uses flat names.
            self.assertIsNotNone(backends.check_signals({path: dict(state, kind="input")}, allow_memory=True))
        for name in ("u..q", "u[0][0].q", "g[00].q", "g[2147483648].q", "u.q;", ".q", "g[i].q"):
            self.assertIsNotNone(backends.check_signals({name: state}, allow_memory=True))
            self.assertIsNotNone(backends._check_trace([{name: 0}], 0))

    def test_scope_and_leaf_must_match(self):
        wave = vcd.parse("""$scope module tb $end
$var reg 1 ! clk $end
$scope module dut $end
$var reg 1 a q $end
$var reg 1 b u.q $end
$scope begin g[1] $end
$var reg 1 c q $end
$upscope $end $upscope $end $upscope $end $enddefinitions $end
#0 0! 0a 0b xc #5 1!
""")
        def match(name):
            return replay.match_states(wave, "tb", "clk", replay.Witness(0, [(name, 1)], [{name: "1"}], []))
        self.assertEqual(match("g[1].q").initial_unknown, ["g[1].q"])
        for path in ("u.q", "g[0].q"):
            with self.assertRaises(replay.Finding) as caught:
                match(path)
            self.assertEqual(caught.exception.reason, "REPLAY_SIGNAL_MISSING")
        wave.vars.append(wave.vars[-1])
        with self.assertRaises(replay.Finding) as caught:
            match("g[1].q")
        self.assertEqual(caught.exception.reason, "REPLAY_MISMATCH")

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


@unittest.skipUnless(all(os.access(os.environ.get(k, ""), os.X_OK) for k in ("KIRIMASIM", "NATIVE_VECTORS")),
                     "KIRIMASIM と NATIVE_VECTORS を指定")
class NestedState(SharedRTL):
    def test_child(self):
        self.check_counter("u")

    def test_generate(self):
        self.check_counter("g")

    def check_counter(self, scope):
        counter = """logic [1:0] n;
  always_ff @(posedge clk) if (!rst_n) n <= 0; else if (step) n <= n + 2'd1;
  assign full = n == 2'd3;"""
        child = "module ctr(input logic clk, rst_n, step, output logic full);\n" + counter + "\nendmodule\n"
        source = "`timescale 1ns/1ps\n" + (child if scope == "u" else "") + """
module dut(input logic clk, rst_n, step);
  logic full, seen;
  """ + ("ctr u (.*);" if scope == "u" else "if (1) begin : g\n  " + counter + "\n  end") + """
  always_ff @(posedge clk) if (!rst_n) seen <= 0; else if (full) seen <= 1;
  logic started = 0;
  always_ff @(posedge clk) started <= 1;
  as_initial_reset: assume property (@(posedge clk) !started |-> !rst_n);
  cp: cover property (@(posedge clk) rst_n && seen);
endmodule
"""
        plan = self.measure("dut", source, {"rst_n": 1, "step": 1}, ["cp"], 8)
        plan["formal"]["backends"] = ["native"]
        self.extra_env = {"NATIVE": os.environ["NATIVE_VECTORS"]}
        (self.tree.root / "plan.json").write_text(json.dumps(plan))
        run = self.run_unr("analyze", "plan.json", "--out", "out/count", "--rerun-baseline")
        self.assertEqual(run.code, 0, run.stdout + run.stderr)
        point = self.documents("count")["report"]["results"][0]
        self.assertEqual(point["verdict"], "REACHABLE")
        check = json.loads((self.out("count") / point["backends"]["native"]["check"] / "check.json").read_bytes())
        self.assertIn(scope + ".n", check["initial_unknown"])
        self.assertEqual([r["values"][scope + ".n"] for r in check["states"][:5]], ["xx", "00", "01", "10", "11"])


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
