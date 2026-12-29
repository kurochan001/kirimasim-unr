"""The counter of docs/user-guide.ja.md: the plan and the table fit the DUT, and the guide's results hold.

The first class needs no tool. The second runs only when FORK, NATIVE,
KIRIMASIM and PROOF_TOOLS name the real tools; otherwise it is skipped and
reported as not run.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import unittest

from kirimasim_unr import targets
from support import REPO, ScanCase

EXAMPLE = "docs/example-counter"
PLAN = f"{EXAMPLE}/plan.json"
TOOLS = {name: os.environ.get(name, "") for name in ("FORK", "NATIVE", "KIRIMASIM", "PROOF_TOOLS")}
READY = all(TOOLS.values()) and os.path.isdir(TOOLS["PROOF_TOOLS"]) and all(
    os.access(TOOLS[name], os.X_OK) for name in ("FORK", "NATIVE", "KIRIMASIM"))
REACHED = ("REACHABLE", "WITNESS_REPLAYED")
CHECKED = ("UNREACHABLE", "CERTIFICATE_CHECKED")


class Files(unittest.TestCase):
    def test_plan_and_table_fit_the_dut(self) -> None:
        dut = (REPO / EXAMPLE / "counter.sv").read_bytes()
        plan = json.loads((REPO / PLAN).read_text(encoding="utf-8"))  # load_plan needs the simulation's output.
        table = targets.load(REPO / EXAMPLE / "targets.json", "targets.json")
        targets.check_table(table, plan["formal"]["top"], plan["formal"]["clock"], hashlib.sha256(dut).hexdigest(), dut.decode())
        points = {(t.kind, t.line, t.column, t.ordinal, t.arm) for t in table.targets}
        for target in plan["targets"]:
            with self.subTest(target["id"]):
                self.assertIn((target["kind"], *target["source"][1:], target["ordinal"], target["arm"]), points)


@unittest.skipUnless(READY, "未実施: FORK、NATIVE、KIRIMASIM、PROOF_TOOLS を指定すると、手引きの例を実際のツールで確かめます")
class Guide(ScanCase):
    fixtures = False

    def setUp(self) -> None:
        super().setUp()
        shutil.copytree(REPO / EXAMPLE, self.tree.root / EXAMPLE)
        (self.tree.root / "runs/example-counter").mkdir(parents=True)
        self.simulate("line,branch", "")

    def simulate(self, kinds: str, prefix: str) -> None:
        for edges in (6, 20):
            run = f"runs/example-counter/{prefix}edges{edges}"
            process = subprocess.run(
                [TOOLS["KIRIMASIM"], "--state=4", "--top=tb", f"--code-coverage={kinds}", f"--coverage={run}.json",
                 f"--result={run}-result.json", f"{EXAMPLE}/counter.sv", f"{EXAMPLE}/tb.sv", f"+edges={edges}"],
                cwd=self.tree.root, capture_output=True, text=True, timeout=300)
            self.assertEqual(process.returncode, 0, process.stderr)

    def analyze(self, name: str, *extra: str, plan: str = PLAN) -> tuple[int, dict, list[str]]:
        run = self.run_unr("analyze", plan, "--out", f"out/{name}", "--informal", TOOLS["FORK"],
                           "--native", TOOLS["NATIVE"], "--kirimasim", TOOLS["KIRIMASIM"],
                           "--proof-tools", TOOLS["PROOF_TOOLS"], *extra)
        self.assertTrue((self.out(name) / "manifest.json").is_file(), run.stderr)
        read = lambda file: json.loads((self.out(name) / file).read_text(encoding="utf-8"))
        return run.code, {r["id"]: r for r in read("report.json")["results"]}, \
            [c["id"] for c in read("review-candidates.json")["candidates"]]

    def assert_points(self, results: dict, wrap: tuple[str, str], guard: tuple[str, str]) -> None:
        self.assertEqual({i: (r["verdict"], r["reason"]) for i, r in results.items()},
                         {"wrap_branch": wrap, "wrap_line": wrap, "guard_branch": guard, "guard_line": guard})

    def test_guide(self) -> None:
        self.assertEqual(self.run_unr("scan", PLAN, "--out", "out/scan").code, 0)
        code, results, candidates = self.analyze("guide", "--rerun-baseline")
        self.assert_points(results, REACHED, CHECKED)
        self.assertEqual((code, candidates), (0, ["guard_branch", "guard_line"]))
        for backend in ("informal", "native"):
            self.assertEqual(results["wrap_line"]["backends"][backend]["sample"], 9)

    @unittest.skipUnless(os.environ.get("UNR_TARGETS"), "UNR_TARGETS に生成器を指定")
    def test_generated_toggles(self) -> None:
        from test_target_producer import extended_producer
        if not extended_producer():
            self.skipTest("unr-targets 0.2 以降")
        self.simulate("toggle", "toggle-")
        data = subprocess.check_output([os.environ["UNR_TARGETS"], "--toggle", "counter", "clk",
                                        f"{EXAMPLE}/counter.sv"], cwd=self.tree.root, timeout=30)
        (self.tree.root / "runs/example-counter/targets-toggle.json").write_bytes(data)
        code, results, candidates = self.analyze("toggle", "--rerun-baseline", plan=f"{EXAMPLE}/plan-toggle.json")
        self.assertEqual((code, candidates, len(results)), (0, [], 8))
        samples = {"c_fall_2": 4, "c_rise_3": 7, "c_fall_3": 8}
        for name, row in results.items():
            if name not in samples:
                self.assertEqual(row["reason"], "ALREADY_HIT")
                continue
            self.assertEqual((row["verdict"], row["reason"]), REACHED)
            for backend in ("informal", "native"):
                self.assertEqual(row["backends"][backend]["sample"], samples[name])

    def test_conditions(self) -> None:
        """The table of the guide: what changes when one part of the plan or the command does."""
        code, results, candidates = self.analyze("no-baseline")
        self.assert_points(results, REACHED, CHECKED)
        self.assertEqual((code, candidates), (0, []))
        self.assertEqual([w["code"] for w in results["guard_line"]["withheld"]], ["BASELINE_NOT_RERUN"])
        self.tree.edit(PLAN, lambda doc: doc["formal"].update(depth=8))
        code, results, candidates = self.analyze("shallow", "--rerun-baseline")
        self.assert_points(results, ("INCONCLUSIVE", "SHELL_COVERED"), CHECKED)
        self.assertEqual((code, len(candidates)), (4, 2))
        self.tree.edit(PLAN, lambda doc: (doc["formal"].update(depth=12), doc.pop("code_target_runs")))
        code, results, candidates = self.analyze("one-run", "--rerun-baseline")
        self.assert_points(results, REACHED, ("INCONCLUSIVE", "MAPPING_NOT_PROVEN"))
        self.assertEqual((code, candidates), (4, []))
        self.tree.edit(PLAN, lambda doc: doc.pop("proof"))
        code, results, candidates = self.analyze("no-proof", "--rerun-baseline")
        self.assert_points(results, REACHED, ("INCONCLUSIVE", "NOT_REACHED_WITHIN_DEPTH"))
        self.assertEqual((code, candidates), (4, []))
        self.tree.edit(PLAN, lambda doc: doc.pop("code_targets"))
        code, results, candidates = self.analyze("no-table", "--rerun-baseline")
        missing = ("UNSUPPORTED", "NO_FORMAL_TARGET")
        self.assert_points(results, missing, missing)
        self.assertEqual((code, candidates), (4, []))


if __name__ == "__main__":
    unittest.main()
