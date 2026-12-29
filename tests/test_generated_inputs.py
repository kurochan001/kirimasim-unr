"""D6 input types. Compare the two elaborations and replay real generated goals."""

import os
import subprocess
import unittest

from kirimasim_unr import replay
from support import ScanCase
from test_target_producer import extended_producer


class EnumInputs(unittest.TestCase):
    def test_only_confirmed_unit_names(self):
        source = """// typedef enum {A, B} missed_t;
typedef enum logic [1:0] {IDLE, GO} mode_t;
module m; typedef enum {OFF, ON} internal_t; endmodule
"""
        aliases = (("x", "missed_t"), ("y", "mode_t"), ("z", "internal_t"), ("t", "mode_t);"))
        self.assertEqual(replay.enum_inputs(source, aliases), {"y": "mode_t"})
        self.assertEqual(replay.enum_inputs(source, ()), {})


@unittest.skipUnless(all(os.environ.get(k) for k in ("KIRIMASIM", "NATIVE_VECTORS", "FORK", "UNR_TARGETS")),
                     "KIRIMASIM、NATIVE_VECTORS、FORK と UNR_TARGETS を指定")
class RealInputs(ScanCase):
    fixtures = False

    def test_enum_input(self):
        if not extended_producer():
            self.skipTest("unr-targets 0.2 以降")
        root = self.tree.root
        self.extra_env = {"NATIVE": os.environ["NATIVE_VECTORS"]}
        (root / "dut.sv").write_text("""typedef enum logic [1:0] {IDLE, GO, STOP} mode_t;
module dut(input logic clk, input mode_t mode);
  logic q = 0;
  always_ff @(posedge clk) if (mode == GO) q <= 1;
endmodule
""")
        (root / "tb.sv").write_text("""module tb;
  logic clk = 0;
  mode_t mode = IDLE;
  dut dut(.*);
  initial begin #5 clk = 1; #5 $finish; end
endmodule
""")
        subprocess.run([os.environ["KIRIMASIM"], "--top=tb", "--single-unit", "--code-coverage=line,branch",
                        "--result=result.json", "--coverage=cov.json", "dut.sv", "tb.sv"],
                       cwd=root, capture_output=True, check=True, timeout=30)
        tool = subprocess.run([os.environ["UNR_TARGETS"], "dut", "clk", "dut.sv"], cwd=root, capture_output=True,
                              check=True, timeout=30)
        (root / "targets.json").write_bytes(tool.stdout)
        branch = next(p for p in self.tree.read("cov.json")["code"]["points"]
                      if p["kind"] == "branch" and p["arm"] == "true" and p["instance"] == "tb.dut")
        self.assertEqual(branch["count"], 0)
        self.tree.write("plan.json", dict(
            schema="kirimasim-unr.plan/1", code_targets="targets.json",
            simulation=dict(result="result.json", coverage="cov.json", top="tb",
                            instance="tb.dut", sources=["dut.sv", "tb.sv"]),
            formal=dict(top="dut", source="dut.sv", clock="clk", edge="posedge", initial="declared_or_free",
                        inputs=[dict(name="mode", width=2)], assumptions=[], depth=3, backends=["informal", "native"],
                        timeout_s=30),
            targets=[dict(id="go", kind="branch", name="tb.dut", source=branch["source"],
                          ordinal=branch["ordinal"], arm="true")]))
        run = self.run_unr("analyze", "plan.json", "--rerun-baseline", "--out", "out/check")
        self.assertEqual(run.code, 0, run.stdout + run.stderr)
        report = self.documents("check")["report"]
        self.assertIn("--single-unit", report["analysis"]["inspect"]["queries"]["simulation"]["argv"])
        for backend in ("informal", "native"):
            r = report["results"][0]["backends"][backend]
            self.assertEqual((r["witness"], r["sample"]), ("REPLAYED", 0))
            bench = (self.out("check") / r["check"] / "replay/replay-1/tb.sv").read_text()
            self.assertIn(".mode($unit::mode_t'(mode))", bench)
            self.assertIn("mode = 2'b01", bench)
