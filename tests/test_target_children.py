"""U3. Measure, search and replay two instances with the same source coordinates."""

from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import unittest

from kirimasim_unr import replay, targets
from kirimasim_unr.errors import InputError
from support import ScanCase, sha256_file
from u4_cases import GENERATOR, PROOF, TOOLS

SIM = os.environ.get("KIRIMASIM", "")
DUT = """module capture(input logic clk, enable, output logic value);
  logic q = 0;
  assign value = q;
  always_ff @(posedge clk) if (enable) q <= 1'b1;
endmodule

module pair_top(input logic clk, go);
  wire a, b;
  capture left(clk, go, a), right(clk, !go, b);
  logic seen = 0;
  always_ff @(posedge clk) seen <= a || b;
endmodule
"""
TB = """module tb;
  logic clk = 0, go = 0;
  pair_top dut(.*);
  initial begin
    go = $test$plusargs("active");
    repeat (2) begin #2 clk = 1; #2 clk = 0; end
    $finish;
  end
endmodule
"""


class ReplayIdentity(unittest.TestCase):
    goal = replay.CodeGoal("branch", "group.left", 4, 28, 0, "true", ("branch",))

    def run_at(self, edges, **hits):
        points = [dict(kind="branch", instance="tb.dut.group." + side, source=[1, 4, 28],
                       ordinal=0, arm="true", count=count) for side, count in hits.items()]
        return replay.ReplayRun(edges, Path("."), coverage={"code": {"points": points}})

    def test_sibling_has_same_coordinates(self):
        for counts, reason in (({"right": 1}, "REPLAY_POINT_NOT_FOUND"),
                               ({"right": 1, "left": 0}, "REACH_TIME_MISMATCH")):
            with self.subTest(counts), self.assertRaises(replay.Finding) as caught:
                replay.check_code_reach_time([self.run_at(1, **counts)], "tb", self.goal, 0)
            self.assertEqual(caught.exception.reason, reason)

    def test_missing_or_mistimed_replay(self):
        at_one, at_two = self.run_at(1, left=0), self.run_at(2, left=1)
        for sample, runs in ((0, []), (0, [at_two]), (1, [at_two]), (1, [at_one]), (1, [at_two, at_one])):
            with self.subTest(sample=sample, runs=runs), self.assertRaises(replay.Finding) as caught:
                replay.check_code_reach_time(runs, "tb", self.goal, sample)
            self.assertEqual(caught.exception.reason, "REPLAY_FAILED")


class InstanceTable(ScanCase):
    fixtures = False

    def test_reader_limits_paths_and_kinds(self):
        row = dict(id="s", instance="unit.grant_2", kind="line", line=4, column=28, ordinal=0,
                   arm="", condition="1'b1")
        doc = dict(schema=targets.SCHEMA, generator={"name": "unr-targets", "version": "0.5/with-children/test"},
                   definitions="code-1", source_sha256="0" * 64, top="t", clock="clk", targets=[row])
        path = self.tree.path("t.json")
        self.tree.write("t.json", doc)
        self.assertEqual(targets.load(path, "t").targets[0].instance, "unit.grant_2")
        for invalid in ("unit[0]", ".unit", "a..b", "a.", "a.0", "foo *", "x; end"):
            with self.subTest(invalid), self.assertRaises(InputError):
                self.tree.write("t.json", dict(doc, targets=[dict(row, instance=invalid)]))
                targets.load(path, "t")
        self.tree.write("t.json", dict(doc, definitions="code-2"))
        with self.assertRaises(InputError):
            targets.load(path, "t")


@unittest.skipUnless(TOOLS and os.access(GENERATOR, os.X_OK) and os.access(SIM, os.X_OK),
                     "未実施: 本体と生成器・両検証器が必要です")
class ChildStatements(ScanCase):
    fixtures = False

    def setUp(self):
        super().setUp()
        self.tree.path("tb.sv").write_text(TB)
        self.tree.path("dut.sv").write_text(DUT)
        trial = subprocess.run([GENERATOR, "--with-children", "pair_top", "clk", "dut.sv"],
                               cwd=self.tree.root, capture_output=True, timeout=30)
        if trial.returncode == 2 and b"usage:" in trial.stderr and b"--with-children" not in trial.stderr:
            self.skipTest("未実施: --with-children に対応した生成器が必要です")
        self.assertEqual(trial.returncode, 0, trial.stderr)

    def measure(self, text=DUT, *flags):
        self.tree.path("dut.sv").write_text(text)
        raw = subprocess.check_output([GENERATOR, *(flags or ("--with-children",)), "pair_top", "clk", "dut.sv"],
                                      cwd=self.tree.root, timeout=30)
        self.tree.path("table.json").write_bytes(raw)
        for mode in ("idle", "active"):
            subprocess.run([SIM, "--top=tb", "--state=4", "--code-coverage=line,branch",
                            f"--coverage={mode}.json", f"--result={mode}-result.json", "dut.sv", "tb.sv", "+" + mode],
                           cwd=self.tree.root, capture_output=True, timeout=30, check=True)

    def plan(self, side, *, proof=False):
        mode, other = ("idle", "active") if side.split(".")[0] == "left" else ("active", "idle")
        name = "tb.dut." + side
        missed = [p for p in self.tree.read(mode + ".json")["code"]["points"]
                  if p["instance"] == name and p["count"] == 0 and p["source"][1] == 4]
        self.assertEqual({p["kind"] for p in missed}, {"line", "branch"})
        plan = dict(schema="kirimasim-unr.plan/1", code_targets="table.json",
                    simulation=dict(top="tb", instance="tb.dut", sources=["dut.sv", "tb.sv"],
                                    coverage=mode + ".json", result=mode + "-result.json"),
                    formal=dict(top="pair_top", source="dut.sv", clock="clk", edge="posedge", depth=3,
                                inputs=[dict(name="go", width=1)], assumptions=[], initial="declared_or_free",
                                backends=["informal", "native"], timeout_s=45),
                    targets=[dict(id=p["kind"], kind=p["kind"], name=name, ordinal=p["ordinal"],
                                  source=p["source"], arm=p["arm"]) for p in missed],
                    code_target_runs=[dict(result=other + "-result.json", coverage=other + ".json")])
        if proof:
            plan["formal"]["assumption_roles"] = {}
            plan["formal"]["required"] = []
            plan["proof"] = dict(routes=["certificate"], timeout_s=60)
        self.tree.write("plan.json", plan)

    def analyze(self, name="scan"):
        return self.run_unr("analyze", "plan.json", "--rerun-baseline", "--out", "out/" + name)

    def check_replays(self, side, sample=0):
        self.plan(side)
        run = self.analyze(side)
        self.assertEqual(run.code, 0, run.stdout + run.stderr)
        docs = self.documents(side)
        self.assertEqual(docs["review"]["candidates"], [])
        check = docs["report"]["analysis"]["targets"]["check"]
        self.assertEqual((check["status"], check["runs"]), ("CHECKED", 2))
        self.assertEqual(check["counts"]["status"], "CONSISTENT")
        self.assertEqual(check["more_runs"][0]["counts"]["status"], "CONSISTENT")
        self.assertEqual(check["regeneration"]["table_sha256"], sha256_file(self.tree.path("table.json")))
        for row in docs["report"]["results"]:
            self.assertEqual(row["verdict"], "REACHABLE")
            self.assertEqual(row["generated_target"]["instance"], side)
            for engine in ("informal", "native"):
                backend = row["backends"][engine]
                self.assertEqual((backend["sample"], backend["witness"]), (sample, "REPLAYED"))
                root = self.out(side) / backend["check"]
                evidence = json.loads((root / "check.json").read_text())
                self.assertEqual(evidence["witness"]["samples"][0]["go"], "1" if side.split(".")[0] == "left" else "0")
                self.assertEqual(evidence["reach_time"]["instance"], "kirimasim_unr_replay.dut." + side)
                expected = ([{"edges": sample, "count": 0}] if sample else []) + [{"edges": sample + 1, "count": 1}]
                self.assertEqual(evidence["reach_time"]["code_counts"], expected)
                original = root / "replay" / f"replay-{sample + 1}" / "dut.sv"
                self.assertEqual(original.read_bytes(), self.tree.path("dut.sv").read_bytes())

    def test_both_directions(self):
        self.measure()
        for mode, expected in (("idle", (0, 2)), ("active", (2, 0))):
            rows = self.tree.read(mode + ".json")["code"]["points"]
            counts = {r["instance"]: r["count"] for r in rows if r["kind"] == "branch" and r["arm"] == "true"}
            self.assertEqual(counts, dict(zip(("tb.dut.left", "tb.dut.right"), expected)))
        for side in ("left", "right"):
            self.check_replays(side)

    def test_delayed_child_uses_its_internal_register(self):
        text = DUT.replace("logic q = 0;", "logic q = 0, valid = 0;").replace(
            "if (enable)", "if (valid)").replace("assign value", "always_ff @(posedge clk) valid <= enable; assign value")
        self.measure(text)
        self.check_replays("left", sample=1)

    def test_nested_path_with_properties_and_conditional_parent(self):
        layer = ("module lane(input logic clk, en, output logic y);\n"
                 "  capture inner(.clk(clk), .enable(en), .value(y));\nendmodule\n")
        text = DUT.replace("module pair_top", layer + "module pair_top").replace("capture left", "lane left")
        text = text.replace("seen <= a || b;", "seen <= go ? a : b;\n  ap: assert property (@(posedge clk) go |-> go);")
        self.measure(text, "--with-children", "--skip-conditional", "--with-properties")
        self.check_replays("left.inner")

    def test_top_only_preserves_unsupported_child(self):
        self.measure(DUT, "--top-only")
        self.plan("left")
        run = self.analyze()
        self.assertEqual(run.code, 4, run.stderr)
        self.assertEqual({r["reason"] for r in self.documents()["report"]["results"]}, {"NO_FORMAL_TARGET"})

    def test_missing_path_swapped_paths_and_conditions(self):
        self.measure()
        self.plan("left")
        original = self.tree.read("table.json")
        for mode, message in (("missing", "absent"), ("swapped", "再生成"), ("condition", "再生成"),
                              ("omitted", "再生成"), ("parent", "同じインスタンス")):
            with self.subTest(mode):
                doc = deepcopy(original)
                rows = doc["targets"]
                if mode == "omitted":
                    doc["targets"] = [r for r in rows if r["instance"] != "right"]
                elif mode == "parent":
                    next(r for r in rows if r.get("parent") and r["instance"] == "left")["parent"] = next(
                        r["id"] for r in rows if r["kind"] == "branch" and r["instance"] == "right")
                else:
                    for row in rows:
                        if mode == "missing" and row["instance"] == "right":
                            row["instance"] = "absent"
                        elif mode == "swapped" and row["instance"]:
                            row["instance"] = "right" if row["instance"] == "left" else "left"
                        elif mode == "condition":
                            row["condition"] = row["condition"].replace("left.", "right.")
                self.tree.write("table.json", doc)
                self.assert_rejected(self.analyze(), 2, message)

    def test_missing_generator(self):
        self.measure()
        self.plan("left")
        self.extra_env = {"UNR_TARGETS": ""}
        self.assert_rejected(self.analyze(), 2, "UNR_TARGETS")

    @unittest.skipUnless(PROOF, "未実施: 証明書の検査が必要です")
    def test_dead_child_and_live_sibling_do_not_give_an_exclusion(self):
        self.measure(DUT.replace("left(clk, go,", "left(clk, 1'b0,"))
        self.plan("left", proof=True)
        run = self.analyze()
        self.assertEqual(run.code, 4, run.stdout + run.stderr)
        docs = self.documents()
        self.assertEqual(docs["review"]["candidates"], [])
        for row in docs["report"]["results"]:
            self.assertEqual(row["reason"], "MAPPING_NOT_PROVEN")
            self.assertIn("子インスタンス", row["message"])
