"""D6. Check the extended producer on the original DUT, with real backends."""

from functools import cache
import json
import os
import shutil
import subprocess
import unittest

from kirimasim_unr import targets
from support import REPO, ScanCase, sha256_file
import test_example_counter as counter
from u4_cases import GENERATOR, GeneratedCase, PROOF, TOOLS

SIM = os.environ.get("KIRIMASIM", "")
U3 = "docs/example-u3"
PLAN = f"{U3}/plan-proof.json"
PROPERTIES = """  ap: assert property (@(posedge clk) en && !lo && !hi |=> lo);
  am: assume property (@(posedge clk) !(hi && lo));
  cp: cover property (@(posedge clk) hi && !lo);"""


@cache
def available():
    if not os.access(GENERATOR, os.X_OK) or not os.access(SIM, os.X_OK):
        return False
    trial = subprocess.check_output([GENERATOR, "fsm_seen", "clk", REPO / U3 / "fsm_seen.sv"], timeout=30)
    return not json.loads(trial)["generator"]["version"].startswith(("0.1/", "0.2/", "0.3/"))


@unittest.skipUnless(TOOLS, "未実施: FORK・NATIVE が必要です")
class Statements(ScanCase):
    fixtures = False

    def setUp(self):
        if not available():
            self.skipTest("未実施: 本体と unr-targets 0.4 以降が必要です")
        super().setUp()
        shutil.copytree(REPO / U3, self.tree.path(U3))
        self.tree.path("runs/example-u3").mkdir()
        self.design = self.tree.path(f"{U3}/fsm_seen.sv")
        self.table = self.tree.path(f"{U3}/targets.json")

    def measure(self, text, *options, directory="runs/example-u3"):
        if text is not None:
            self.design.write_text(text)
        raw = subprocess.check_output([GENERATOR, *options, "fsm_seen", "clk", self.design], timeout=30)
        self.table.write_bytes(raw)
        self.assertEqual(json.loads(raw)["source_sha256"], sha256_file(self.design))
        for mode in ("idle", "drive"):
            base = f"{directory}/{mode}"
            run = subprocess.run([SIM, "--top=tb", "--state=4", "--code-coverage=line,branch",
                                  f"--coverage={base}.json", f"--result={base}-result.json",
                                  f"{U3}/{self.design.name}", f"{U3}/tb.sv", "+" + mode],
                                 cwd=self.tree.root, capture_output=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)

    def analyze(self, expected, plan=PLAN):
        run = self.run_unr("analyze", plan, "--rerun-baseline", "--out", "out/check")
        self.assertEqual(run.code, expected, run.stdout + run.stderr)
        doc = self.documents("check")
        report = doc["report"]
        check = report["analysis"]["targets"]["check"]
        self.assertEqual(check["status"], "CHECKED")
        return self.by_id(doc)[0], doc["review"]["candidates"], report["analysis"]

    def properties(self, statements):
        self.measure(self.design.read_text().replace("endmodule", statements + "\nendmodule"), "--with-properties")
        self.tree.edit(PLAN, lambda d: d["formal"].update(assumptions=["am"], assumption_roles={"am": "environment"},
                                                         required=["cp"]))

    @unittest.skipUnless(PROOF, "未実施: 証明書の検査が必要です")
    def test_unchanged_assertions_assumptions_and_required_cover(self):
        self.properties(PROPERTIES)
        rows, candidates, analysis = self.analyze(0)
        for key in ("seen10_branch", "seen10_line"):
            self.assertEqual(rows[key]["verdict"], "REACHABLE")
            for engine in ("informal", "native"):
                answer = rows[key]["backends"][engine]
                self.assertEqual((answer["sample"], answer["witness"]), (2, "REPLAYED"))
        self.assertEqual({r["id"] for r in candidates}, {"seen11_branch", "seen11_line"})
        proof = analysis["proof"]
        self.assertEqual(proof["required"], {"cp": "REACHABLE"})
        self.assertEqual(proof["scope"]["assumptions"], [{"label": "am", "role": "environment"}])
        self.assertEqual(proof["without_environment"]["disabled_assumptions"], ["am"])

    def test_unlisted_assumption_still_fails_inventory(self):
        self.properties(PROPERTIES)
        rows, candidates, _ = self.analyze(3, f"{U3}/plan.json")
        self.assertEqual({r["reason"] for r in rows.values()}, {"ASSUMPTIONS_MISMATCH"})
        self.assertEqual(candidates, [])

    @unittest.skipUnless(PROOF, "未実施: 証明書の検査が必要です")
    def test_conditional_arms_do_not_hide_other_points_or_enter_review(self):
        # A multibyte comment precedes the operator, so its column is a byte offset.
        old = "hi <= !hi && lo;"
        text = self.design.read_text().replace(old, "hi <= /* 保持 */ en ? (!hi && lo) : hi;")
        text = text.replace("endmodule", PROPERTIES.splitlines()[0] + "\nendmodule")
        self.measure(text, "--with-properties", "--skip-conditional")
        idle = self.tree.read("runs/example-u3/idle.json")
        arms = [p for p in idle["code"]["points"] if p["instance"] == "tb.dut"
                and p["kind"] == "branch" and p["source"][1] == 9]
        self.assertEqual([(p["arm"], p["count"]) for p in arms], [("true", 0), ("false", 0)])
        self.assertFalse(any(t.kind == "branch" and t.line == 9 for t in targets.load(self.table, "t").targets))
        plan = self.tree.read(PLAN)
        for p in arms:
            plan["targets"].append(dict(id="mux_" + p["arm"], kind="branch", name=p["instance"],
                                        source=p["source"], ordinal=p["ordinal"], arm=p["arm"]))
        self.tree.write(PLAN, plan)
        rows, candidates, _ = self.analyze(4)
        for arm in ("true", "false"):
            row = rows["mux_" + arm]
            self.assertEqual((row["verdict"], row["reason"]), ("UNSUPPORTED", "CONDITIONAL_NOT_SUPPORTED"))
            self.assertEqual(row["backends"], {})
        self.assertEqual(rows["seen10_line"]["reason"], "WITNESS_REPLAYED")
        self.assertEqual(rows["seen10_branch"]["reason"], "WITNESS_REPLAYED")
        self.assertEqual({r["id"] for r in candidates}, {"seen11_line", "seen11_branch"})

    @unittest.skipUnless(PROOF, "未実施: 証明書の検査が必要です")
    def test_extended_example_does_not_map_child_or_conditional_points(self):
        directory = "runs/example-u3/extended"
        self.tree.path(directory).mkdir()
        self.design = self.tree.path(f"{U3}/fsm_hierarchy.sv")
        self.table = self.tree.path(f"{directory}/targets.json")
        self.measure(None, "--with-properties", "--skip-conditional", "--top-only", directory=directory)
        doc = self.tree.read(f"{directory}/targets.json")
        self.assertEqual(doc["default_parameters"], {"ENABLE": "1"})
        self.assertTrue(all(t["line"] < 23 for t in doc["targets"]))
        rows, candidates, analysis = self.analyze(4, f"{U3}/plan-extended.json")
        self.assertEqual(analysis["inspect"]["hierarchy"]["instances"], ["", "u"])
        self.assertEqual(analysis["proof"]["required"], {"cp": "REACHABLE"})
        for key in ("seen10_branch", "seen10_line"):
            self.assertEqual(rows[key]["reason"], "WITNESS_REPLAYED")
            for engine in ("informal", "native"):
                self.assertEqual(rows[key]["backends"][engine]["sample"], 2)
        self.assertEqual({r["id"] for r in candidates}, {"seen11_branch", "seen11_line"})
        for key in ("mux_true", "mux_false", "child_branch"):
            reason = "NO_FORMAL_TARGET" if key == "child_branch" else "CONDITIONAL_NOT_SUPPORTED"
            self.assertEqual((rows[key]["verdict"], rows[key]["reason"]), ("UNSUPPORTED", reason))
            self.assertEqual(rows[key]["backends"], {})

    @unittest.skipUnless(PROOF, "未実施: 証明書の検査が必要です")
    def test_required_cover_blocked_by_assumption_holds_back_candidates(self):
        self.properties("""  cp: cover property (@(posedge clk) hi && !en);
  am: assume property (@(posedge clk) hi |-> en);""")
        rows, candidates, analysis = self.analyze(2)
        self.assertEqual(analysis["proof"]["required"], {"cp": "UNREACHABLE"})
        for key in ("seen11_line", "seen11_branch"):
            self.assertEqual(rows[key]["reason"], "OVERCONSTRAINED")
        self.assertEqual(candidates, [])


@unittest.skipUnless(counter.READY, "未実施: 本体・両検証器と証明書の検査が必要です")
class Reset(ScanCase):
    fixtures = False
    simulate = counter.Guide.simulate
    analyze = counter.Guide.analyze

    def test_reset_guide_generates_the_table_after_adding_the_assumption(self):
        if not available():
            self.skipTest("未実施: unr-targets 0.4 以降が必要です")
        shutil.copytree(REPO / counter.EXAMPLE, self.tree.path(counter.EXAMPLE))
        self.tree.path("runs/example-counter").mkdir()
        dut = self.tree.path(f"{counter.EXAMPLE}/counter.sv")
        text = dut.read_text().replace("c = '0;", "c;")
        dut.write_text(text.replace("endmodule", """  logic at_start = 1'b1;
  always_ff @(posedge clk) at_start <= 1'b0;
  as_initial_reset: assume property (@(posedge clk) !at_start || !rst_n);
  cp_wrap: cover property (@(posedge clk) c == 4'd9 && en);
endmodule"""))
        self.tree.edit(counter.PLAN, lambda d: d["formal"].update(assumptions=["as_initial_reset"],
                       assumption_roles={"as_initial_reset": "reset"}, required=["cp_wrap"]))
        self.simulate("line,branch", "")
        raw = subprocess.check_output([GENERATOR, "--with-properties", "counter", "clk", dut], timeout=30)
        self.assertEqual(json.loads(raw)["source_sha256"], sha256_file(dut))
        self.tree.path(f"{counter.EXAMPLE}/targets.json").write_bytes(raw)
        code, rows, candidates = self.analyze("reset", "--rerun-baseline")
        self.assertEqual((code, candidates), (0, ["guard_branch", "guard_line"]))
        scope = self.documents("reset")["report"]["analysis"]["proof"]["scope"]
        self.assertEqual(scope["kind"], "reset")
        for name in ("wrap_line", "wrap_branch"):
            for engine in ("informal", "native"):
                self.assertEqual(rows[name]["backends"][engine]["sample"], 10)


@unittest.skipUnless(PROOF, "未実施: 両検証器と証明書の検査が必要です")
class PropertyEvents(GeneratedCase):

    def produce(self):
        if not available():
            self.skipTest("未実施: unr-targets 0.4 以降が必要です")
        data = subprocess.check_output([GENERATOR, "--" + self.kind, "--with-properties", "ring", "clk", self.design],
                                       timeout=30)
        self.tree.path(self.table).write_bytes(data)
        return targets.load(self.tree.path(self.table), self.table)

    def regenerate(self):
        self.design.write_text(self.design.read_text().replace("endmodule",
                               "  ap: assert property (@(posedge clk) en && q == 2'd0 |=> q == 2'd1);\nendmodule"))
        self.example()
        rows, candidates, check = self.analyze()
        repeat = check["regeneration"]
        self.assertEqual(repeat["status"], "CHECKED")
        self.assertEqual(repeat["execution"]["argv"][1:3], ["--with-properties", "--" + self.kind])
        return rows, candidates


class PropertyExpressions(PropertyEvents):
    kind = "expression"

    def test_check_with_the_recorded_property_option(self):
        rows, candidates = self.regenerate()
        self.assert_replayed(rows["true_0"], 1)
        self.assert_candidates(candidates, {"false_masked_0", "false_masked_1"})


class PropertyMachines(PropertyEvents):
    kind = "fsm"

    def test_check_with_the_recorded_property_option(self):
        rows, candidates = self.regenerate()
        self.assert_replayed(rows["arc_2_0"], 2)
        self.assert_candidates(candidates, {"state_3", "arc_2_1", "arc_3_0"})
