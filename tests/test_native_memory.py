"""Replay only driven inputs, observe every word without depositing the solver's initial values."""

import json
import os
import unittest

from common_rtl import SharedRTL
from kirimasim_unr import backends, replay
from kirimasim_unr.plan import FormalInput

WORD = dict(kind="state", width=8, left=7, right=0, signed=False)


class Words(unittest.TestCase):
    def test_only_declared_constant_state_words(self):
        valid = {"mem[-1]": WORD, "mem[0]": WORD}
        self.assertIsNone(backends.check_signals(valid, allow_memory=True))
        self.assertIsNotNone(backends.check_signals(valid))  # No words in the scalar induction contract.
        for name in ("mem[q]", "mem[0][1]", "mem[0].data", "mem[1];", "mem[-0]", "mem[00]", "mem[2147483648]"):
            self.assertIsNotNone(backends.check_signals({name: WORD}, allow_memory=True), name)
        for change in ({"mem": WORD}, {"mem[0]": dict(WORD, kind="input")}, {"mem[0]": dict(WORD, signed=True)}):
            self.assertIsNotNone(backends.check_signals(valid | change, allow_memory=True))
        row = {"mem[-1]": "10000001", "mem[0]": "01100001"}
        self.assertIsNone(backends._check_trace([row], 0, valid))
        self.assertIsNotNone(backends._check_trace([row], 0))

    def test_probe_cannot_overwrite_an_input(self):
        signals = {"unr_word_0": dict(kind="input", width=1, left=0, right=0, signed=False), "mem[-1]": WORD}
        trace = [{"unr_word_0": 1, "mem[-1]": "01100110"}]
        witness = replay.witness_from_trace(trace, 0, (FormalInput("unr_word_0", 1),), signals)
        text = replay.testbench("tb", "ram", "clk", witness, 1, "test")
        self.assertIn("wire [7:0] unr_word_0_ = dut.mem[-1];", text)
        self.assertNotIn("01100110", text)


RAM = """`timescale 1ns/1ps
module ram(input logic clk, rst_n, we, addr, input logic [7:0] d);
  logic at_start = 1'b1;
  logic [7:0] mem [0:1];
  logic [7:0] rd;
  logic wrote;
  always_ff @(posedge clk) begin
    at_start <= 1'b0;
    if (!rst_n) begin
      mem[0] <= 8'd0;
      mem[1] <= 8'd0;
      rd <= 8'd0;
      wrote <= 1'b0;
    end else begin
      if (we) mem[addr] <= d;
      rd <= mem[addr];
      wrote <= we;
    end
  end
  as_initial_reset: assume property (@(posedge clk) !at_start || !rst_n);
  for (genvar i = 0; i < 2; ++i) begin : slot
    wire [7:0] data = mem[i];
    ap_write: assert property (@(posedge clk) we && rst_n && addr == i |=> data == $past(d));
  end
  cp_read: cover property (@(posedge clk) rst_n && wrote && rd == 8'ha5);
endmodule
"""


@unittest.skipUnless(all(os.access(os.environ.get(k, ""), os.X_OK) for k in ("KIRIMASIM", "NATIVE_MEMORY")),
                     "メモリー対応の NATIVE_MEMORY と KIRIMASIM を指定")
class RealMemory(SharedRTL):
    def exercise(self, reset, *, signed=False):
        source = RAM if reset else RAM.replace("mem[0] <= 8'd0;", "").replace("mem[1] <= 8'd0;", "")
        if signed:
            source = (source.replace("we, addr,", "we, input logic signed addr,")
                      .replace("[7:0] mem [0:1]", "[0:7] mem [-1:0]").replace("mem[1]", "mem[-1]")
                      .replace("i = 0; i < 2", "i = -1; i < 1"))
        plan = self.measure("ram", source, {"rst_n": 1, "we": 1, "addr": 1, "d": 8}, ["cp_read"], 5)
        plan["formal"].update(backends=["native"], native_antecedents=True)
        self.extra_env = {"NATIVE": os.environ["NATIVE_MEMORY"]}
        (self.tree.root / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        run = self.run_unr("analyze", "plan.json", "--out", "out/ram", "--rerun-baseline")
        self.assertEqual(run.code, 0 if reset else 4, run.stdout + run.stderr)
        docs = self.documents("ram")
        self.assertEqual(docs["review"]["candidates"], [])
        report = docs["report"]
        self.assertEqual(report["analysis"]["findings"], [])
        checks = report["analysis"]["backends"]["native"]["antecedents"]
        self.assertEqual(set(checks), {"slot[0].ap_write", f"slot[{-1 if signed else 1}].ap_write"})
        return report["results"][0]

    def test_write_and_read_previous_value(self):
        self.check_words(False)

    def test_negative_index_and_ascending_word(self):
        self.check_words(True)

    def check_words(self, signed):
        result = self.exercise(True, signed=signed)
        self.assertEqual(result["verdict"], "REACHABLE")
        native = result["backends"]["native"]
        self.assertEqual((native["sample"], native["witness"]), (3, "REPLAYED"))
        check = json.loads((self.out("ram") / native["check"] / "check.json").read_bytes())
        second = "mem[-1]" if signed else "mem[1]"
        self.assertTrue({"mem[0]", second} <= set(check["initial_unknown"]))
        states = [s["values"] for s in check["states"]]
        memory = ["00000000", "00000000"]
        for before, after in zip(states[1:], states[2:]):
            addr = int(before["addr"])
            self.assertEqual(after["rd"], memory[addr])
            if before["we"] == "1":
                memory[addr] = before["d"]
            self.assertEqual([after["mem[0]"], after[second]], memory)
        self.assertEqual(states[-1]["rd"], "10100101")

    def test_failed_assertions_in_a_generate_block(self):
        # The witness writes a word, which breaks slot[...].ap_write: a finding, not a failure of the replay.
        source = RAM.replace("data == $past(d)", "data != $past(d)")
        plan = self.measure("ram", source, {"rst_n": 1, "we": 1, "addr": 1, "d": 8}, ["cp_read"], 5)
        plan["formal"].update(backends=["native"])
        self.extra_env = {"NATIVE": os.environ["NATIVE_MEMORY"]}
        (self.tree.root / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        run = self.run_unr("analyze", "plan.json", "--out", "out/broken")
        self.assertEqual(run.code, 0, run.stdout + run.stderr)
        report = self.documents("broken")["report"]
        self.assertEqual(report["results"][0]["reason"], "WITNESS_REPLAYED")
        self.assertEqual({f["id"] for f in report["analysis"]["findings"]}, {"slot[0].ap_write", "slot[1].ap_write"})
        native = report["results"][0]["backends"]["native"]
        check = json.loads((self.out("broken") / native["check"] / "check.json").read_bytes())
        failed = {f["label"] for f in check["assert_failures"]}
        self.assertTrue(failed and failed <= {"slot[0].ap_write", "slot[1].ap_write"}, failed)

    def test_arbitrary_initial_word_is_not_a_replayed_witness(self):
        result = self.exercise(False)
        self.assertEqual(result["backends"]["native"]["sample"], 2)
        self.assertEqual((result["verdict"], result["reason"]), ("INCONCLUSIVE", "WITNESS_NEEDS_INITIAL_STATE"))
