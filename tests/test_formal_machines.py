"""Generate common formal-tests DUTs in a temp tree and check their UNR outcomes.

Set FORMAL_TESTS to a trusted checkout providing machines.py. Only the
generator is loaded. Calculate first hits separately from the transition
table and the initial reset, including single-bit mutations.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import runpy
import subprocess
import unittest

from support import ScanCase

ROOT = os.environ.get("FORMAL_TESTS")
GENERATOR = Path(ROOT) / "machines.py" if ROOT else None
READY = (GENERATOR and GENERATOR.is_file() and os.path.isdir(os.environ.get("PROOF_TOOLS", ""))
         and all(os.access(os.environ.get(name, ""), os.X_OK) for name in ("FORK", "KIRIMASIM", "NATIVE_VECTORS")))
TESTBENCH = """`timescale 1ns/1ps
module tb;
  logic clk, rst_n, sel;
  TOP dut(.clk(clk), .rst_n(rst_n), .sel(sel));
  initial begin
    clk = 0;
    rst_n = 0;
    sel = 0;
    repeat (2) begin
      #5 clk = 1;
      #5 clk = 0;
      rst_n = 1;
    end
    $finish;
  end
endmodule
"""


def shortest(table: int, flip: int | None) -> tuple[dict[int, int], int | None]:
    """Breadth-first distances after reset. Each row holds a pair of two-bit destinations."""
    actual = table if flip is None else table ^ (1 << flip)
    first = {0: 1}
    frontier = [0]
    while frontier:
        following = []
        for state in frontier:
            for select in (0, 1):
                dest = (actual >> (4 * state + 2 * select)) & 3
                if dest not in first:
                    first[dest] = first[state] + 1
                    following.append(dest)
        frontier = following
    violation = first.get(flip // 4) if flip is not None else None
    return first, violation + 1 if violation is not None else None


def invariant(first: dict[int, int]) -> str:
    """Before the initial reset the register pair is free."""
    terms = ["at_start"]
    for state in sorted(first):
        hi, lo = ("hi" if state & 2 else "!hi"), ("lo" if state & 1 else "!lo")
        terms.append(f"({hi} && {lo})")
    return " || ".join(terms)


class Oracle(unittest.TestCase):
    def test_transitions_and_mutations(self):
        self.assertEqual(shortest(0x0FA5, None), ({0: 1, 1: 2, 2: 3, 3: 4}, None))
        self.assertEqual(shortest(0x0FA5, 8), ({0: 1, 1: 2, 2: 3, 3: 4}, 4))
        self.assertEqual(shortest(0, 0), ({0: 1, 1: 2}, 2))
        self.assertEqual(shortest(0, 15), ({0: 1}, None))


@unittest.skipUnless(READY, "未実施: FORMAL_TESTS、FORK、KIRIMASIM、NATIVE_VECTORS、PROOF_TOOLS を指定")
class CommonMachines(ScanCase):
    fixtures = False

    def exercise(self, table: int, flip: int | None, top: str, name: str, induct: str = ""):
        api = runpy.run_path(str(GENERATOR))
        machine = api["Machine"](table, flip)
        goals = api["GOALS"]
        self.extra_env = {"NATIVE": os.environ["NATIVE_INDUCTION" if induct else "NATIVE_VECTORS"]}
        root = self.tree.root
        (root / "fsm.sv").write_text(api["source"](top, machine), encoding="utf-8")
        (root / "tb.sv").write_text(TESTBENCH.replace("TOP", top), encoding="utf-8")
        result = subprocess.run([os.environ["KIRIMASIM"], "--state=4", "--top=tb", "--coverage=cov.json",
                                 "--result=result.json", "fsm.sv", "tb.sv"],
                                cwd=root, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        cov = json.loads((root / "cov.json").read_bytes())
        pos = {r["name"]: r["source"] for r in cov["directives"] if r["kind"] == "cover-property"}
        self.assertEqual(set(pos), {"tb.dut." + goal for goal in goals})
        plan = {
            "schema": "kirimasim-unr.plan/1",
            "simulation": {"result": "result.json", "coverage": "cov.json", "top": "tb",
                           "instance": "tb.dut", "sources": ["fsm.sv", "tb.sv"]},
            "formal": {"top": top, "source": "fsm.sv", "clock": "clk", "edge": "posedge",
                       "initial": "declared_or_free", "inputs": [{"name": k, "width": 1} for k in ("rst_n", "sel")],
                       "assumptions": ["as_initial_reset"], "assumption_roles": {"as_initial_reset": "reset"},
                       "required": ["cp_q0"], "depth": 5, "backends": ["informal", "native"], "timeout_s": 30},
            "targets": [{"id": goal, "kind": "cover-property", "name": "tb.dut." + goal,
                         "source": pos["tb.dut." + goal], "label": goal} for goal in goals],
            "proof": {"routes": ["certificate"], "timeout_s": 30},
        }
        first, violation = shortest(table, flip)
        if induct:
            plan["proof"]["routes"].append("induction")
            if induct == "certificate":
                plan["proof"]["import_invariants"] = True
            else:
                plan["proof"]["invariants"] = {goal: invariant(first) for q, goal in enumerate(goals) if q not in first}
        (root / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        run = self.run_unr("analyze", "plan.json", "--out", f"out/{name}", "--rerun-baseline")
        self.assertEqual(run.code, 0, run.stdout + run.stderr)
        docs = self.documents(name)
        rows = docs["report"]["results"]
        self.assertEqual([r["id"] for r in rows], list(goals))
        self.assertEqual((rows[0]["scan"], rows[0]["reason"]), ("HIT", "ALREADY_HIT"))
        for q, row in enumerate(rows[1:], 1):
            if q in first:
                self.assertEqual(row["verdict"], "REACHABLE")
                for tool in ("informal", "native"):
                    detail = row["backends"][tool]
                    self.assertEqual((detail["sample"], detail["witness"]), (first[q], "REPLAYED"))
            else:
                self.assertEqual((row["verdict"], row["proof"]["check"]), ("UNREACHABLE", "VALID"))
                if induct:
                    self.assertEqual(row["induction"]["status"], "ALL_UNSAT")
                    self.assertEqual(row["induction"]["origin"], induct)
                # The assertion uses $past. InFormal's history state has no DUT counterpart in the VCD.
                self.assertIn("UNINITIALIZED_STATE", {r["code"] for r in row["withheld"]})
        self.assertEqual(docs["review"]["candidates"], [])
        found = sorted((f["backend"], f["id"], f["sample"]) for f in docs["report"]["analysis"]["findings"])
        expected = [] if violation is None else [(b, "ap_next", violation) for b in ("informal", "native")]
        self.assertEqual(found, expected)

    def test_machines(self):
        for top in ("split_fsm", "packed_fsm"):
            for table, flip in ((0, None), (0x0FA5, None), (0, 0), (0, 15), (0x0FA5, 8)):
                with self.subTest(top=top, table=table, flip=flip):
                    self.exercise(table, flip, top, f"{top}-{table}-{flip}")

    @unittest.skipUnless(os.access(os.environ.get("NATIVE_INDUCTION", ""), os.X_OK),
                         "未実施: NATIVE_INDUCTION に --induct 対応版を指定")
    def test_induction_preserves_the_four_state_gate(self):
        for origin in ("plan", "certificate"):
            with self.subTest(origin=origin):
                self.exercise(0, 0, "split_fsm", origin, induct=origin)
