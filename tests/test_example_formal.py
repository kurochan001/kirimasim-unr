"""U1 with the real tools: the example and four variants, through the checkers and kirimasim.

``RealAnalyze`` runs only when FORK names the fork's kirimasim-formal (with
informal in the same directory) and KIRIMASIM names kirimasim 0.6.1;
``RealBoth`` also needs NATIVE, the native kirimasim-formal-native.
Otherwise the tests are skipped and reported as not run.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

from support import PLAN, U1_FIXTURES, ScanCase

FORK = os.environ.get("FORK", "")
NATIVE = os.environ.get("NATIVE", "")
KIRIMASIM = os.environ.get("KIRIMASIM", "")
READY = bool(FORK and KIRIMASIM and os.access(FORK, os.X_OK) and os.access(KIRIMASIM, os.X_OK))
BOTH = READY and bool(NATIVE and os.access(NATIVE, os.X_OK))
SKIP_REASON = (
    "未実施: 環境変数 FORK にフォークの kirimasim-formal、KIRIMASIM に kirimasim 0.6.1 を指定すると、"
    "実際の検証器と再生で U1a の B01・B02・B08・B10〜B12・B15 を確かめます"
)
SKIP_BOTH = "未実施: FORK と KIRIMASIM に加えて NATIVE に kirimasim-formal-native を指定すると、両方式で確かめます"


@unittest.skipUnless(READY, SKIP_REASON)
class RealAnalyze(ScanCase):
    fixtures = False

    def simulate(self, coverage: str, result: str, dut: str, tb: str, args: list[str]) -> None:
        process = subprocess.run(
            [KIRIMASIM, "--state=4", "--top=tb", f"--coverage={coverage}", f"--result={result}", dut, tb, *args],
            cwd=self.tree.root, capture_output=True, text=True, timeout=300)
        self.assertEqual(process.returncode, 0, process.stderr)

    def analyze(self, plan: str, name: str, *extra: str) -> tuple[int, dict]:
        run = self.run_unr("analyze", plan, "--out", f"out/{name}", "--informal", FORK, "--native", NATIVE,
                           "--kirimasim", KIRIMASIM, *extra)
        self.assertTrue((self.out(name) / "manifest.json").is_file(), run.stderr)
        report = json.loads((self.out(name) / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["exit_code"], run.code)
        return run.code, {r["id"]: (r["verdict"], r["reason"]) for r in report["results"]} | {"": report}

    backends = ["informal"]

    def formal_statuses(self, name: str) -> dict[str, str]:
        """U1d: formal.json's status of each check, with every trace inside out/ (the --regress-out)."""
        formal = json.loads((self.out(name) / "formal.json").read_text(encoding="utf-8"))
        for check in formal["checks"]:
            if "trace" in check:
                self.assertTrue((self.tree.root / "out" / check["trace"]).is_file(), check["trace"])
        return {c["name"]: c["status"] for c in formal["checks"]}

    def example_plan(self, depth: int) -> None:
        self.simulate("runs/example/idle.json", "runs/example/idle-result.json", "docs/example/fsm.sv",
                      "docs/example/tb.sv", ["+idle"])
        self.tree.edit(PLAN, lambda doc: doc["formal"].update(backends=self.backends, depth=depth))

    def test_b01_depth_two(self) -> None:
        self.example_plan(2)
        code, verdicts = self.analyze(PLAN, "b01")
        self.assertEqual(code, 4)
        self.assertEqual(verdicts["state_10"], ("INCONCLUSIVE", "NO_WITNESS_WITHIN_BUDGET"))
        self.assertEqual(verdicts["state_11"], ("INCONCLUSIVE", "NO_WITNESS_WITHIN_BUDGET"))

    def test_b02_depth_three_and_b15_baseline(self) -> None:
        self.example_plan(3)
        (self.tree.root / "out").mkdir(exist_ok=True)
        code, verdicts = self.analyze(PLAN, "b02", "--rerun-baseline", "--regress-out", "out")
        self.assertEqual(code, 4)
        self.assertEqual(verdicts["state_10"], ("REACHABLE", "WITNESS_REPLAYED"))
        self.assertEqual(verdicts["state_11"], ("INCONCLUSIVE", "NO_WITNESS_WITHIN_BUDGET"))
        self.assertEqual(self.formal_statuses("b02"), {"state_10": "reached", "state_11": "unknown"})  # R01
        report = verdicts[""]
        self.assertEqual(report["results"][0]["backends"]["informal"]["sample"], 2)
        self.assertEqual(report["analysis"]["baseline"]["differences"], [])
        self.assertEqual(report["analysis"]["inspect"]["status"], "CHECKED")

    def variant(self, name: str, edges: int, en: str, **formal) -> tuple[int, dict]:
        directory = Path("variants") / name
        (self.tree.root / directory).mkdir(parents=True)
        shutil.copyfile(U1_FIXTURES / f"{name}.sv", self.tree.root / directory / "dut.sv")
        steps = "".join(f"    en = 1'b{en};\n    #5 clk = 1'b1;\n    #5 clk = 1'b0;\n" for _ in range(edges))
        (self.tree.root / directory / "tb.sv").write_text(
            "module tb;\n  logic clk, en;\n  fsm dut(.clk(clk), .en(en));\n  initial begin\n    clk = 1'b0;\n"
            f"{steps}    $finish;\n  end\nendmodule\n", encoding="utf-8")
        self.simulate(f"{directory}/cov.json", f"{directory}/res.json", f"{directory}/dut.sv",
                      f"{directory}/tb.sv", [])
        coverage = self.tree.read(f"{directory}/cov.json")
        targets = [{"id": row["name"].split(".")[-1], "kind": row["kind"], "name": row["name"],
                    "source": row["source"], "label": row["name"].split(".")[-1]}
                   for row in coverage["directives"]]
        plan = {
            "schema": "kirimasim-unr.plan/1",
            "simulation": {"result": "res.json", "coverage": "cov.json", "top": "tb", "instance": "tb.dut",
                           "sources": ["dut.sv", "tb.sv"]},
            "formal": {"top": "fsm", "source": "dut.sv", "clock": "clk", "edge": "posedge",
                       "initial": "declared_or_free", "inputs": [{"name": "en", "width": 1}],
                       "assumptions": [], "depth": 3, "backends": self.backends, "timeout_s": 60, **formal},
            "targets": targets,
        }
        self.tree.write(f"{directory}/plan.json", plan)
        return self.analyze(f"{directory}/plan.json", name)

    def test_b08_contradicting_assumptions(self) -> None:
        code, verdicts = self.variant("contra", 1, "1", assumptions=["as_on", "as_late"])
        self.assertEqual(code, 2)
        self.assertEqual(verdicts["cp_10"], ("INCONSISTENT", "LEGAL_PATHS_END"))
        self.assertEqual(verdicts["cp_01"], ("INCONSISTENT", "LEGAL_PATHS_END"))
        early = next(r for r in verdicts[""]["results"] if r["id"] == "cp_01")
        self.assertEqual(early["backends"]["informal"]["witness"], "REPLAYED")

    def test_b10_failing_assert(self) -> None:
        code, verdicts = self.variant("failing", 4, "0")
        self.assertEqual(code, 4)
        self.assertEqual(verdicts["cp_10"], ("REACHABLE", "WITNESS_REPLAYED"))
        findings = verdicts[""]["analysis"]["findings"]
        self.assertEqual([(f["id"], f["sample"]) for f in findings], [("ap_never_10", 2)])

    def test_b11_explicit_x(self) -> None:
        code, verdicts = self.variant("xval", 4, "0")
        self.assertEqual(code, 4)
        self.assertEqual(verdicts["cp_10"], ("UNSUPPORTED", "FOUR_STATE_DIFFERENCE"))

    def test_b12_free_initial_state(self) -> None:
        code, verdicts = self.variant("free", 4, "0")
        self.assertEqual(code, 4)
        self.assertEqual(verdicts["cp_10"], ("INCONCLUSIVE", "WITNESS_NEEDS_INITIAL_STATE"))
        self.assertEqual(verdicts["cp_11"], ("INCONCLUSIVE", "WITNESS_NEEDS_INITIAL_STATE"))



@unittest.skipUnless(BOTH, SKIP_BOTH)
class RealBoth(RealAnalyze):
    """The same designs with both checkers (U1b)."""

    backends = ["informal", "native"]

    @unittest.skipUnless(os.access(os.environ.get("NATIVE_DETAILS", ""), os.X_OK),
                         "未実施: NATIVE_DETAILS に --details 対応版を指定")
    def test_native_budget(self) -> None:
        self.example_plan(32)
        limits = {"query_timeout_ms": 500, "total_timeout_s": 15}
        self.tree.edit(PLAN, lambda doc: doc["formal"].update(native_budget=limits))
        run = self.run_unr("analyze", PLAN, "--out", "out/n1", "--informal", FORK, "--native",
                           os.environ["NATIVE_DETAILS"], "--kirimasim", KIRIMASIM, "--rerun-baseline")
        self.assertEqual(run.code, 4, run.stderr)
        report = self.documents("n1")["report"]
        self.assertEqual(report["analysis"]["backends"]["native"]["internal_budget"], limits)
        self.assertEqual([(r["backends"]["native"]["reason"], r["backends"]["native"]["checked_samples"])
                          for r in report["results"]], [("witness", 3), ("bound_exhausted", 32)])
        self.assertEqual(report["results"][0]["backends"]["native"]["witness"], "REPLAYED")

    def test_b01_depth_two(self) -> None:
        self.example_plan(2)
        code, verdicts = self.analyze(PLAN, "b01")
        self.assertEqual(code, 4)
        self.assertEqual(verdicts["state_10"], ("INCONCLUSIVE", "NOT_REACHED_WITHIN_DEPTH"))
        self.assertEqual(verdicts["state_11"], ("INCONCLUSIVE", "NOT_REACHED_WITHIN_DEPTH"))

    def test_b02_depth_three_and_b15_baseline(self) -> None:
        self.example_plan(3)
        (self.tree.root / "out").mkdir(exist_ok=True)
        code, verdicts = self.analyze(PLAN, "b02", "--rerun-baseline", "--regress-out", "out")
        self.assertEqual(code, 4)
        self.assertEqual(verdicts["state_10"], ("REACHABLE", "WITNESS_REPLAYED"))
        self.assertEqual(verdicts["state_11"], ("INCONCLUSIVE", "NOT_REACHED_WITHIN_DEPTH"))
        self.assertEqual(self.formal_statuses("b02"), {"state_10": "reached", "state_11": "unreached"})  # R01
        state_10 = verdicts[""]["results"][0]
        self.assertEqual({n: (r["sample"], r["witness"]) for n, r in state_10["backends"].items()},
                         {"informal": (2, "REPLAYED"), "native": (2, "REPLAYED")})

    def test_b08_contradicting_assumptions(self) -> None:
        code, verdicts = self.variant("contra", 1, "1", assumptions=["as_on", "as_late"])
        self.assertEqual(code, 2)
        self.assertEqual(verdicts["cp_10"], ("INCONSISTENT", "LEGAL_PATHS_END"))
        early = next(r for r in verdicts[""]["results"] if r["id"] == "cp_01")
        self.assertEqual({n: r["witness"] for n, r in early["backends"].items()},
                         {"informal": "REPLAYED", "native": "REPLAYED"})

    def test_b10_failing_assert(self) -> None:
        code, verdicts = self.variant("failing", 4, "0")
        self.assertEqual(code, 4)
        self.assertEqual(verdicts["cp_10"], ("REACHABLE", "WITNESS_REPLAYED"))
        self.assertEqual(verdicts["cp_11"], ("INCONCLUSIVE", "NOT_REACHED_WITHIN_DEPTH"))
        findings = verdicts[""]["analysis"]["findings"]
        self.assertEqual([(f["backend"], f["id"], f["sample"]) for f in findings],
                         [("informal", "ap_never_10", 2), ("native", "ap_never_10", 2)])

    def test_b11_explicit_x(self) -> None:
        code, verdicts = self.variant("xval", 4, "0")
        self.assertEqual(code, 4)
        self.assertEqual(verdicts["cp_10"], ("UNSUPPORTED", "FOUR_STATE_DIFFERENCE"))
        native = verdicts[""]["analysis"]["backends"]["native"]
        if "problem" in native:  # Native versions before the support for X literals.
            self.assertEqual(native["problem"]["reason"], "BACKEND_REJECTED_INPUT")
        else:
            record = verdicts[""]["results"][0]["backends"]["native"]
            self.assertEqual(record["witness"], "FOUR_STATE_DIFFERENCE")
            check = json.loads((self.out("xval") / record["check"] / "check.json").read_bytes())
            self.assertTrue(all("literal" in r for r in check["unknown_reads"]))
            self.assertNotIn("replays", check)


if __name__ == "__main__":
    unittest.main()
