"""Fixed-length assertion diagnostics and variable bit selections in the native checker."""

import json
import os
import unittest

from common_rtl import SharedRTL

SEQUENCE = """`timescale 1ns/1ps
module m(input logic clk, rst_n, en);
  logic at_start = 1'b1;
  always_ff @(posedge clk) at_start <= 1'b0;
  as_initial_reset: assume property (@(posedge clk) !at_start || !rst_n);
  rule: assert property (@(posedge clk) rst_n && en |-> !en ##3 !en);
  rep: assert property (@(posedge clk) rst_n && en |=> (!en)[*3]);
  cp: cover property (@(posedge clk) rst_n && !en);
endmodule
"""

BIT_SELECT = """`timescale 1ns/1ps
module m(input logic clk, rst_n, d, input logic [1:0] addr);
  logic at_start = 1'b1;
  logic [3:0] q;
  always_ff @(posedge clk) begin
    at_start <= 1'b0;
    if (!rst_n) q <= 4'b0000;
    else q[addr] <= d;
  end
  as_initial_reset: assume property (@(posedge clk) !at_start || !rst_n);
  wire selected = q[addr];
  cp: cover property (@(posedge clk) rst_n && selected && q == 4'b1001);
endmodule
"""


@unittest.skipUnless(all(os.access(os.environ.get(k, ""), os.X_OK) for k in ("KIRIMASIM", "NATIVE_SEQUENCES")),
                     "KIRIMASIM と固定遅延・反復に対応した NATIVE_SEQUENCES を指定")
class RealSequences(SharedRTL):
    def exercise(self, source, inputs, depth):
        plan = self.measure("m", source, {"rst_n": 1, **inputs}, ["cp"], depth)
        plan["formal"].update(backends=["native"], native_antecedents=True)
        self.extra_env = {"NATIVE": os.environ["NATIVE_SEQUENCES"]}
        (self.tree.root / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        run = self.run_unr("analyze", "plan.json", "--out", f"out/d{depth}", "--rerun-baseline")
        self.assertEqual(run.code, 0, run.stdout + run.stderr)
        return self.documents(f"d{depth}")["report"]

    def test_failure_and_last_observation(self):
        for depth in (4, 5):
            with self.subTest(depth=depth):
                report = self.exercise(SEQUENCE, {"en": 1}, depth)
                analysis = report["analysis"]
                failures = {p["id"]: p["sample"] for p in analysis["findings"]}
                self.assertEqual(failures, {"rule": 1, "rep": 2})
                triggers = analysis["backends"]["native"]["antecedents"]
                item = (dict(status="REACHED", reason="witness", checked_samples=5, sample=1, completion_sample=4)
                        if depth == 5 else dict(status="NOT_REACHED", reason="bound_exhausted", checked_samples=4))
                self.assertEqual(triggers, {"rule": item, "rep": item})
                self.assertEqual(report["results"][0]["reason"], "WITNESS_REPLAYED")

    def test_read_and_write_selected_bit(self):
        report = self.exercise(BIT_SELECT, {"addr": 2, "d": 1}, 4)
        result = report["results"][0]["backends"]["native"]
        self.assertEqual((result["sample"], result["witness"]), (3, "REPLAYED"))
        check = json.loads((self.out("d4") / result["check"] / "check.json").read_bytes())
        values = [s["values"] for s in check["states"]]
        word = 0
        for before, after in zip(values[1:], values[2:]):
            index = int(before["addr"], 2)
            word = (word & ~(1 << index)) | (int(before["d"]) << index)
            self.assertEqual(int(after["q"], 2), word)
        self.assertEqual(word, 9)
