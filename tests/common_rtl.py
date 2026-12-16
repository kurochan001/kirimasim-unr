"""Make the same fresh four-state baseline for DUTs from kirimasim-formal-tests."""

import json
import os
import subprocess

from support import ScanCase


def testbench(top, inputs, release):
    ports = ", ".join(f".{name}({name})" for name in ("clk", *inputs))
    zeros = " ".join(f"{name} = 0;" for name in inputs)
    return f"""`timescale 1ns/1ps
module tb;
  logic clk, {", ".join(inputs)};
  {top} dut({ports});
  initial begin
    clk = 0;
    {zeros}
    repeat (2) begin
      #5 clk = 1;
      #5 clk = 0;
      rst_n = {int(release)};
    end
    $finish;
  end
endmodule
"""


class SharedRTL(ScanCase):
    fixtures = False

    def measure(self, top, source, inputs, goals, depth, *, release=False):
        root = self.tree.root
        (root / "dut.sv").write_text(source, encoding="utf-8")
        (root / "tb.sv").write_text(testbench(top, inputs, release), encoding="utf-8")
        result = subprocess.run([os.environ["KIRIMASIM"], "--state=4", "--top=tb", "--coverage=cov.json",
                                 "--result=result.json", "dut.sv", "tb.sv"],
                                cwd=root, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        cov = json.loads((root / "cov.json").read_bytes())
        pos = {r["name"]: r["source"] for r in cov["directives"] if r["kind"] == "cover-property"}
        self.assertEqual(set(pos), {"tb.dut." + goal for goal in goals})
        return {
            "schema": "kirimasim-unr.plan/1",
            "simulation": {"result": "result.json", "coverage": "cov.json", "top": "tb",
                           "instance": "tb.dut", "sources": ["dut.sv", "tb.sv"]},
            "formal": {"top": top, "source": "dut.sv", "clock": "clk", "edge": "posedge",
                       "initial": "declared_or_free", "inputs": [{"name": k, "width": 1} for k in inputs],
                       "assumptions": ["as_initial_reset"], "assumption_roles": {"as_initial_reset": "reset"},
                       "depth": depth, "backends": ["informal", "native"], "timeout_s": 30},
            "targets": [{"id": goal, "kind": "cover-property", "name": "tb.dut." + goal,
                         "source": pos["tb.dut." + goal], "label": goal} for goal in goals],
        }
