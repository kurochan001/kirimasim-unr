"""U4c. Initial observation, entries and directed arcs must agree with P12 M5."""

import random
import unittest

from kirimasim_unr import targets
from kirimasim_unr.errors import InputError
from support import ScanCase
from u4_cases import GeneratedCase, PROOF, TOOLS

IMPOSSIBLE = {"state_3", "arc_2_1", "arc_3_0"}
REACHED = {"state_1": 0, "state_2": 1, "arc_0_1": 0, "arc_1_2": 1, "arc_2_0": 2}


class StateTable(ScanCase):
    fixtures = False

    def table(self, edit=lambda rows: None):
        arms = ["state@0", "state@2", "state@other", "state@unknown", "arc@0-2", "arc@2-0", "arc@other"]
        rows = [{"id": f"f{i}", "kind": "fsm", "instance": "", "line": 2, "column": 12, "ordinal": i,
                 "arm": arm, "signal": "q", "initial": "2'd2"} for i, arm in enumerate(arms)]
        for i in (0, 1, 4, 5):
            rows[i]["condition"] = "en"
        edit(rows)
        self.tree.write("table.json", {"schema": targets.SCHEMA, "definitions": "code-4", "top": "m",
                                        "clock": "clk", "source_sha256": "1" * 64, "targets": rows,
                                        "generator": {"name": "example", "version": "0"}})
        return targets.load(self.tree.path("table.json"), "table.json")

    def test_structure_uses_observed_changes(self):
        table = self.table()
        self.assertEqual([t.arm for t in table.targets if t.starts_here], ["state@2"])
        self.assertEqual(len(table.monitor_labels()), 4)
        self.assertEqual(table.targets[0].event.observation("q"), ("!(q == 2'd0)", "q == 2'd0"))
        self.assertEqual(table.targets[4].event.observation("q"), ("q == 2'd0", "q == 2'd2"))
        self.assertEqual(table.targets[5].event.observation("q"), ("q == 2'd2", "q == 2'd0"))

    def test_reject_ambiguous_state_or_arc(self):
        for edit in (lambda r: r.pop(), lambda r: r[0].update(initial="2'd0"), lambda r: r[0].update(signal="d"),
                     lambda r: r[4].update(arm="arc@0-0"), lambda r: r[4].update(arm="arc@1-2"),
                     lambda r: r[4].update(arm="arc@0-4"), lambda r: r[2].update(condition="1'b0"),
                     lambda r: r[1].pop("condition"), lambda r: r[2].update(arm="state@3"),
                     lambda r: r[0].update(initial="2'd5"), lambda r: r[0].update(initial="1'bx")):
            with self.subTest(edit=edit), self.assertRaises(InputError):
                self.table(edit)


class StateMachine(GeneratedCase):
    kind = "fsm"

    def test_c07_held_values_and_random(self):
        rng = random.Random(20261231)
        for seq in ("0" * 7, "1111", "10xz" + "".join(rng.choices("01xz", k=128))):
            with self.subTest(seq=seq):
                steps = "".join(f"  en = 1'b{a}; #5 clk = 1; #5 clk = 0;\n" for a in seq)
                counts = self.compare("module tb; logic clk = 0, en; ring dut(.*); initial begin\n"
                                      + steps + "  $finish; end endmodule\n")
                self.assertEqual(len(counts), 11)
                self.assertEqual(sum(counts.values()), 1 + 2 * seq.count("1"))

    def test_nonzero_start_and_last_enabled_assignment(self):
        self.design.write_text("""module ring(input logic clk, en);
  logic [3:0] q = 4'd10;
  always_ff @(posedge clk) case (q)
    4'd10: begin q <= 4'd2; if (en) q <= 4'd10; end
    4'd2: if (en) q <= 4'd2; else q <= 4'd10;
  endcase
endmodule
""")
        steps = "".join(f"  en = 1'b{a}; #5 clk = 1; #5 clk = 0;\n" for a in "10x1z0")
        counts = self.compare("module tb; logic clk = 0, en; ring dut(.*); initial begin\n"
                              + steps + "  $finish; end endmodule\n")
        self.assertEqual({key[-1]: count for key, count in counts.items() if count},
                         {"state@10": 3, "state@2": 2, "arc@2-10": 2, "arc@10-2": 2})

    def check_results(self, rows, check, proof):
        self.assertEqual(check["status"], "CHECKED")
        self.assertEqual(check["distinct_counts"], {"fsm": 2})
        for run in [check, *check["more_runs"]]:
            self.assertEqual(run["counts"]["status"], "CONSISTENT")
        self.assertEqual(rows["state_0"]["scan"], "HIT")
        for name in ("state_unknown", "arc_other"):
            self.assertEqual(rows[name]["reason"], "FSM_UNCLASSIFIED")
        for name, sample in REACHED.items():
            self.assert_replayed(rows[name], sample)
        for name in IMPOSSIBLE:
            self.assertEqual(rows[name]["verdict"], "UNREACHABLE" if proof else "INCONCLUSIVE")

    @unittest.skipUnless(TOOLS, "未実施: 両検証器が必要です")
    def test_c03_c13_search(self):
        self.example()
        self.tree.edit(self.plan, lambda plan: plan.pop("proof"))
        rows, candidates, check = self.analyze()
        self.check_results(rows, check, False)
        self.assertEqual(candidates, [])

    @unittest.skipUnless(PROOF, "未実施: 両検証器と証明書の検査が必要です")
    def test_c03_c13_certificate(self):
        self.example()
        rows, candidates, check = self.analyze()
        self.check_results(rows, check, True)
        self.assertEqual(check["regeneration"]["status"], "CHECKED")
        self.assert_candidates(candidates, IMPOSSIBLE)

    @unittest.skipUnless(PROOF, "未実施: 両検証器と証明書の検査が必要です")
    def test_equal_counts_do_not_hide_swapped_arcs(self):
        self.example()

        def swap(doc):
            # 1 -> 2 and 2 -> 0 both count once on drive and zero on idle/unknown.
            a, b = doc["targets"][6:8]
            a["condition"], b["condition"] = b["condition"], a["condition"]
        self.tree.edit(self.table, swap)
        rows, candidates, check = self.analyze(2)
        drive = check["more_runs"][0]["counts"]
        self.assertEqual(drive["mismatches"], [])
        self.assertEqual(len(drive["decisions"]), 2)
        self.assertEqual(rows["arc_1_2"]["reason"], "DECISION_VIOLATED")
        self.assertEqual(candidates, [])
