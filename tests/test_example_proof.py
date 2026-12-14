"""U2b with the real tools: the examples L0 and L1 through the upstream shell and the pinned checkers.

Runs only when FORK names the fork's kirimasim-formal (with the upstream
shell informal in the same directory), KIRIMASIM names kirimasim 0.6.1 and
PROOF_TOOLS names a directory with Certifaiger, the AIGER tools and Kissat
(docs/notes/u2a-investigation-2026-12-14.ja.md). Otherwise every test is
skipped and reported as not run. The expected classes of L1 come from the
handbook's items.json.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest

from support import REPO, ScanCase

FORK = os.environ.get("FORK", "")
KIRIMASIM = os.environ.get("KIRIMASIM", "")
PROOF_TOOLS = os.environ.get("PROOF_TOOLS", "")
READY = bool(FORK and KIRIMASIM and PROOF_TOOLS and os.access(FORK, os.X_OK) and os.access(KIRIMASIM, os.X_OK)
             and os.path.isdir(PROOF_TOOLS))
SKIP_REASON = ("未実施: FORK にフォークの kirimasim-formal、KIRIMASIM に kirimasim 0.6.1、PROOF_TOOLS に証明書の"
               "検査器のディレクトリを指定すると、例題 L0・L1 の証明を実際のツールで確かめます")
CHECKED = ("UNREACHABLE", "CERTIFICATE_CHECKED")
REACHED = ("REACHABLE", "WITNESS_REPLAYED")
L1_RUNS = (("command_unit", "tb_command_unit"), ("guarded_unit", "tb_guarded_unit"),
           ("guarded_unit_functional", "tb_guarded_unit"), ("guarded_unit_overconstrained", "tb_guarded_unit"))


@unittest.skipUnless(READY, SKIP_REASON)
class RealProof(ScanCase):
    fixtures = False

    def setUp(self) -> None:
        super().setUp()
        shutil.copytree(REPO / "docs" / "example-l1", self.tree.root / "docs" / "example-l1")
        (self.tree.root / "runs" / "example-l1").mkdir(parents=True)
        shutil.copyfile(REPO / "docs" / "example" / "plan-proof.json", self.tree.path("docs/example/plan-proof.json"))

    def simulate(self, coverage: str, result: str, *args: str) -> None:
        process = subprocess.run([KIRIMASIM, "--state=4", "--top=tb", f"--coverage={coverage}",
                                  f"--result={result}", *args],
                                 cwd=self.tree.root, capture_output=True, text=True, timeout=300)
        self.assertEqual(process.returncode, 0, process.stderr)

    def analyze(self, plan: str, name: str) -> tuple[int, dict, dict]:
        run = self.run_unr("analyze", plan, "--out", f"out/{name}", "--informal", FORK, "--kirimasim", KIRIMASIM,
                           "--proof-tools", PROOF_TOOLS, "--rerun-baseline")
        self.assertTrue((self.out(name) / "manifest.json").is_file(), run.stderr)
        report = json.loads((self.out(name) / "report.json").read_text(encoding="utf-8"))
        review = json.loads((self.out(name) / "review-candidates.json").read_text(encoding="utf-8"))
        self.assertEqual(report["exit_code"], run.code)
        return run.code, report, review

    @staticmethod
    def verdicts(report: dict) -> dict:
        return {r["id"]: (r["verdict"], r["reason"]) for r in report["results"]}

    def l0(self, name: str) -> tuple[int, dict, dict]:
        self.simulate("runs/example/idle.json", "runs/example/idle-result.json", "docs/example/fsm.sv",
                      "docs/example/tb.sv", "+idle")
        self.tree.edit("docs/example/plan-proof.json", lambda doc: doc["formal"].update(backends=["informal"]))
        return self.analyze("docs/example/plan-proof.json", name)

    def test_p02_l0(self) -> None:
        code, report, review = self.l0("l0")
        self.assertEqual(code, 0)
        self.assertEqual(self.verdicts(report), {"state_10": REACHED, "state_11": CHECKED})
        self.assertEqual([c["id"] for c in review["candidates"]], ["state_11"])
        self.assertEqual(review["candidates"][0]["engine"], "informal-ic3")
        self.assertEqual(review["candidates"][0]["evidence_kind"], "invariant")

    def test_p03_initial_values(self) -> None:
        _, original, _ = self.l0("original")
        keys = {r["id"]: r for r in json.loads((self.out("original") / "points.json").read_text())["points"]}
        # Without the declared initial values the two-valued model may start in 11: the old proof is gone.
        self.tree.edit_text("docs/example/fsm.sv", "logic hi = 1'b0;\n  logic lo = 1'b0;",
                            "logic hi;\n  logic lo;")
        code, report, review = self.l0("free")
        self.assertNotEqual(self.verdicts(report)["state_11"][0], "UNREACHABLE")
        self.assertEqual(review["candidates"], [])
        state_11 = next(r for r in report["results"] if r["id"] == "state_11")
        self.assertEqual(state_11["proof"]["status"], "covered")
        points = json.loads((self.out("free") / "points.json").read_text())["points"]
        self.assertNotEqual(points[1]["model_key"], keys["state_11"]["model_key"])
        self.assertNotEqual(code, 0)

    def l1(self, plan: str) -> tuple[int, dict, dict]:
        for name, tb in L1_RUNS:
            self.simulate(f"runs/example-l1/{name}.json", f"runs/example-l1/{name}-result.json",
                          f"docs/example-l1/{name}.sv", f"docs/example-l1/{tb}.sv")
        return self.analyze(f"docs/example-l1/{plan}", plan.removesuffix(".json"))

    def test_l04_command_unit(self) -> None:
        code, report, review = self.l1("plan-command-unit-proof.json")
        self.assertEqual(code, 0)
        verdicts = self.verdicts(report)
        for item in ("cu-line-l26-default", "cu-fsm-arc-default-idle"):
            self.assertEqual(verdicts[item], CHECKED, item)
        self.assertEqual(sum(v == REACHED for v in verdicts.values()), 8)
        self.assertEqual([c["id"] for c in review["candidates"]], ["cu-line-l26-default", "cu-fsm-arc-default-idle"])
        self.assertEqual({c["scope"]["kind"] for c in review["candidates"]}, {"reset"})

    def test_l04_guarded_unit(self) -> None:
        # GU_GUARD needs the helper held<LIMIT in the handbook; IC3 finds it on its own.
        code, report, review = self.l1("plan-guarded-unit-proof.json")
        self.assertEqual(code, 0)
        self.assertEqual(self.verdicts(report), {"gu-deny": REACHED, "gu-stall": REACHED, "gu-guard": CHECKED,
                                                 "gu-test": REACHED})
        self.assertEqual([c["id"] for c in review["candidates"]], ["gu-guard"])

    def test_l04_functional_mode(self) -> None:
        code, report, review = self.l1("plan-guarded-unit-functional-proof.json")
        self.assertEqual(code, 0)
        self.assertEqual(self.verdicts(report), {"gu-deny": REACHED, "gu-stall": REACHED, "gu-guard": CHECKED,
                                                 "gu-test": CHECKED})
        self.assertEqual(report["analysis"]["proof"]["required"],
                         {"g_add": "REACHABLE", "g_deny": "REACHABLE", "g_wait": "REACHABLE", "g_stall": "REACHABLE"})
        candidates = {c["id"]: c for c in review["candidates"]}
        self.assertEqual(set(candidates), {"gu-guard", "gu-test"})
        self.assertEqual(candidates["gu-test"]["scope"]["kind"], "environment")
        # GU_TEST depends on the contract: without it the shell covers it.
        self.assertEqual(candidates["gu-test"]["without_environment"]["status"], "covered")
        self.assertEqual(candidates["gu-guard"]["without_environment"]["status"], "unreachable")

    def test_l05_overconstrained(self) -> None:
        code, report, review = self.l1("plan-guarded-unit-overconstrained.json")
        self.assertEqual(code, 2)
        verdicts = self.verdicts(report)
        self.assertEqual(verdicts["gu-deny"], ("INCONSISTENT", "OVERCONSTRAINED"))
        self.assertEqual(verdicts["gu-guard"], ("INCONSISTENT", "OVERCONSTRAINED"))
        self.assertEqual(report["analysis"]["proof"]["required"]["g_deny"], "UNREACHABLE")
        self.assertEqual(review["candidates"], [])


if __name__ == "__main__":
    unittest.main()
