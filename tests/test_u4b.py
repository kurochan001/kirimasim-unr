"""U4b. Both short-circuit operators against the simulator and independent proofs."""

from itertools import product
import random
import unittest

from kirimasim_unr import targets, terms
from kirimasim_unr.errors import InputError
from support import ScanCase
from u4_cases import GeneratedCase, PROOF, TOOLS

IMPOSSIBLE = {"false_masked_0", "false_masked_1"}
UNKNOWN = {"unknown_0", "unknown_1", "true_masked_1"}


class ExpressionTable(ScanCase):
    fixtures = False

    def table(self, op="&&", edit=lambda rows: None):
        rows = [{"id": f"e{i}", "kind": "expression", "instance": "", "line": 4, "column": 10,
                 "ordinal": i, "arm": name, "left": "a", "right": "b", "operator": op}
                for i, name in enumerate(terms.ARMS)]
        for i, row in enumerate(rows):
            if i not in (4, 9, 7 if op == "&&" else 8):
                row["condition"] = "a"
        edit(rows)
        self.tree.write("table.json", {"schema": targets.SCHEMA, "definitions": "code-3", "top": "m",
                                        "clock": "clk", "source_sha256": "1" * 64, "targets": rows,
                                        "generator": {"name": "example", "version": "0"}})
        return targets.load(self.tree.path("table.json"), "table.json")

    def test_search_never_encodes_the_unknown_as_a_binary_constant(self):
        for op in ("&&", "||"):
            table = self.table(op)
            dut = "module m(input logic clk, a, b); endmodule"
            sim, _ = targets.monitor_source(dut, table, "clk")
            formal, _ = targets.monitor_source(dut, table, "clk", simulation=False)
            self.assertIn("===", sim)
            self.assertNotIn("===", formal)
            self.assertNotIn("!==", formal)
            self.assertEqual(len(table.monitor_labels()), 8)
            for row in table.targets:
                self.assertIn(row.label + ":", sim)
                self.assertEqual(row.label + ":" in formal, row.searchable)
                self.assertEqual(row.expression.needs_four_state_proof(row.ordinal),
                                 row.ordinal in ((2, 6) if op == "&&" else (3, 5)))

    def test_only_a_complete_two_term_expression(self):
        for edit in (lambda rows: rows.pop(), lambda rows: rows[0].update(arm="false@0"),
                     lambda rows: rows[2].update(left="c"), lambda rows: rows[3].update(operator="&"),
                     lambda rows: rows[3].update(operator="||"), lambda rows: rows[3].pop("condition"),
                     lambda rows: rows[7].update(condition="1'b0"), lambda rows: rows[9].update(ordinal=11),
                     lambda rows: rows[0].update(right="d;")):
            with self.subTest(edit=edit), self.assertRaises(InputError):
                self.table(edit=edit)


class Expression(GeneratedCase):
    kind = "expression"

    def test_c04_c07_all_pairs_and_random(self):
        rng = random.Random(20261231)
        for op, context in product(("&&", "||"), ("if", "rhs")):
            with self.subTest(op=op, context=context):
                expr = f"a {op} b"
                body = f"if ({expr}) q <= a;" if context == "if" else f"q <= {expr};"
                self.design.write_text("module ring(input logic clk, a, b); logic q = 0;\n"
                                       f"always_ff @(posedge clk) {body}\nendmodule\n")
                seq = list(product("01xz", repeat=2))
                seq += rng.choices(seq, k=128)
                steps = "".join(f"  a = 1'b{a}; b = 1'b{b}; #5 clk = 1; #5 clk = 0;\n" for a, b in seq)
                counts = self.compare("module tb; logic clk = 0, a, b; ring dut(.*); initial begin\n"
                                      + steps + "  $finish; end endmodule\n")
                self.assertEqual(len(counts), 11)
                self.assertEqual(sum(counts.values()), 2 * len(seq))
                self.assertEqual({key[-1] for key, count in counts.items() if not count},
                                 {("false" if op == "&&" else "true") + f"-masked@{i}" for i in range(2)})

    def check_results(self, rows, check, proof):
        self.assertEqual(check["status"], "CHECKED")
        self.assertEqual(check["distinct_counts"], {"expression": 3})
        for run in [check, *check["more_runs"]]:
            self.assertEqual(run["counts"]["status"], "CONSISTENT")
        for name in ("false_0", "skipped_1"):
            self.assertEqual(rows[name]["scan"], "HIT")
        for name in UNKNOWN:
            self.assertEqual(rows[name]["reason"], "FOUR_STATE_ONLY")
        for name, sample in {"true_0": 1, "true_1": 1, "true_masked_0": 0, "false_1": 0}.items():
            self.assert_replayed(rows[name], sample)
        for name in IMPOSSIBLE:
            self.assertEqual(rows[name]["verdict"], "UNREACHABLE" if proof else "INCONCLUSIVE")

    @unittest.skipUnless(TOOLS, "未実施: 両検証器が必要です")
    def test_c13_search(self):
        self.example()
        self.tree.edit(self.plan, lambda plan: plan.pop("proof"))
        rows, candidates, check = self.analyze()
        self.check_results(rows, check, False)
        self.assertEqual(candidates, [])

    @unittest.skipUnless(PROOF, "未実施: 両検証器と証明書の検査が必要です")
    def test_c13_certificate(self):
        self.example()
        rows, candidates, check = self.analyze()
        self.check_results(rows, check, True)
        self.assert_candidates(candidates, IMPOSSIBLE)

    @unittest.skipUnless(PROOF, "未実施: 両検証器と証明書の検査が必要です")
    def test_c07_wrong_goal_only_exposed_by_the_second_run(self):
        self.example()
        self.tree.edit(self.table, lambda doc: doc["targets"][0].update(condition="1'b0"))
        rows, candidates, check = self.analyze(2)
        self.assertEqual(check["status"], "FAILED")
        self.assertEqual(check["counts"]["status"], "CONSISTENT")
        self.assertEqual(check["more_runs"][0]["counts"]["status"], "MISMATCH")
        self.assertEqual(len(check["failed"]), 11)
        self.assertEqual(rows["true_0"]["verdict"], "MAPPING_ERROR")
        self.assertEqual(candidates, [])

    @unittest.skipUnless(PROOF, "未実施: 両検証器と証明書の検査が必要です")
    def test_same_counts_cannot_authenticate_an_operand(self):
        self.example()
        # Equivalent on every measured sample. This is no longer the AST of the DUT.
        def change(doc):
            for row in doc["targets"]:
                row["left"] = "(en || (q == 2'd3))"
        self.tree.edit(self.table, change)
        rows, candidates, check = self.analyze()
        self.assertEqual(check["regeneration"]["status"], "FAILED")
        self.assertEqual(check["counts"]["status"], "CONSISTENT")
        self.assertEqual(rows["false_masked_0"]["reason"], "MAPPING_NOT_PROVEN")
        self.assertEqual(candidates, [])

    @unittest.skipUnless(PROOF, "未実施: 両検証器と証明書の検査が必要です")
    def test_missing_generator_withholds_proofs_but_not_replay(self):
        self.example()
        self.extra_env = {"UNR_TARGETS": ""}
        rows, candidates, check = self.analyze()
        self.assertEqual(check["regeneration"]["status"], "NOT_RUN")
        self.assert_replayed(rows["true_0"], 1)
        self.assertEqual(rows["false_masked_1"]["reason"], "MAPPING_NOT_PROVEN")
        self.assertEqual(candidates, [])
