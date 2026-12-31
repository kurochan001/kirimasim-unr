"""Run the generated U4 examples, with the simulator's counters as the oracle."""

import json
import os
import shutil
import subprocess
import unittest

from kirimasim_unr import targets
from support import REPO, ScanCase
import test_example_u4 as reference

GENERATOR = os.environ.get("UNR_TARGETS", "")
TOOLS = all(os.access(tool, os.X_OK) for tool in (reference.FORK, reference.NATIVE))
PROOF = TOOLS and os.path.isdir(reference.PROOF)


@unittest.skipUnless(os.access(GENERATOR, os.X_OK) and os.access(reference.SIM, os.X_OK),
                     "未実施: UNR_TARGETS と KIRIMASIM に本体の生成器とシミュレータを指定")
class GeneratedCase(ScanCase):
    fixtures = False
    simulate = reference.Reference.simulate
    kind: str

    def setUp(self):
        super().setUp()
        probe = subprocess.check_output([GENERATOR, "fsm_seen", "clk", REPO / "docs/example-u3/fsm_seen.sv"],
                                        timeout=30)
        if json.loads(probe)["generator"]["version"].startswith(("0.1/", "0.2/")):
            self.skipTest("未実施: 式・状態の生成には開発版の unr-targets が必要です")
        self.plan = f"docs/example-u4/plan-{self.kind}.json"
        self.table = f"runs/example-u4/targets-{self.kind}.json"
        self.design = self.tree.path("docs/example-u4/ring.sv")
        shutil.copytree(REPO / "docs/example-u4", self.design.parent)
        self.runs = self.tree.path("runs/example-u4")
        self.runs.mkdir()

    def produce(self):
        data = subprocess.check_output([GENERATOR, "--" + self.kind, "ring", "clk", self.design],
                                       timeout=30)
        self.tree.path(self.table).write_bytes(data)
        return targets.load(self.tree.path(self.table), self.table)

    def example(self):
        self.produce()
        for mode in ("idle", "drive", "unknown"):
            self.simulate(mode, "--code-coverage=expression,fsm")

    def compare(self, bench: str):
        """Compare every monitor and every original count, including originally unselected points."""
        self.tree.path("docs/example-u4/tb.sv").write_text(bench)
        table = self.produce()
        measured = self.simulate("original", "--code-coverage=" + self.kind)
        original = self.design.read_text()
        monitored, _ = targets.monitor_source(original, table, "clk")
        self.design.write_text(monitored)
        try:
            observed = self.simulate("observed", "--code-coverage=" + self.kind)
        finally:
            self.design.write_text(original)
        self.assertEqual(measured["code"]["points"], observed["code"]["points"])
        counts = {(*p["source"][1:], p["ordinal"], p["arm"]): p["count"] for p in measured["code"]["points"]
                  if p["instance"] == "tb.dut"}
        hits = {d["name"].split(".")[-1]: d["successes"] for d in observed["directives"]}
        for target in table.targets:
            key = (target.line, target.column, target.ordinal, target.arm)
            if target.event and not target.searchable:
                self.assertEqual(counts[key], 0, target.id)
            else:
                self.assertEqual(hits[target.label] + int(target.starts_here), counts[key], target.id)
        for label in table.monitor_labels():
            self.assertEqual(hits[label], 0, label)
        return counts

    def analyze(self, expected=4):
        run = self.run_unr("analyze", self.plan, "--out", "out/result", "--rerun-baseline",
                           "--native", reference.NATIVE)
        self.assertEqual(run.code, expected, run.stderr + run.stdout[-1000:])
        docs = self.documents("result")
        return ({r["id"]: r for r in docs["report"]["results"]}, docs["review"]["candidates"],
                docs["report"]["analysis"]["targets"]["check"])

    def assert_replayed(self, row, sample):
        self.assertEqual(row["verdict"], "REACHABLE", row)
        self.assertEqual(set(row["backends"]), {"native", "informal"})
        for backend in row["backends"].values():
            self.assertEqual((backend["witness"], backend["sample"]), ("REPLAYED", sample))

    def assert_candidates(self, candidates, ids):
        self.assertEqual({row["id"] for row in candidates}, ids)
        for row in candidates:
            self.assertEqual((row["kind"], row["review"]), (self.kind, "PENDING"))
            self.assertTrue(row["structure"]["anchored"])
            self.assertEqual(row["structure"]["monitors"], {"unr_x_" + row["target"]["id"]: "PROVEN"})
            self.assertEqual(len(row["table"]["count_runs"]), 3)
