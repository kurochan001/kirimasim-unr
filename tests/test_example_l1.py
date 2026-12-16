"""U1c with the real tools: example L1 (docs/example-l1) through the fork and kirimasim.

Runs only when FORK names the fork's kirimasim-formal (with informal in the
same directory) and KIRIMASIM names kirimasim 0.6.1; otherwise every test is
skipped and reported as not run. The expected classes come from the
handbook's items.json; the samples are the handbook's SBY step counts minus 2.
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
READY = bool(FORK and KIRIMASIM and os.access(FORK, os.X_OK) and os.access(KIRIMASIM, os.X_OK))
SKIP_REASON = ("未実施: 環境変数 FORK にフォークの kirimasim-formal、KIRIMASIM に kirimasim 0.6.1 を指定すると、"
               "例題 L1 を実際の検証器と再生で確かめます")
L1 = REPO / "docs" / "example-l1"
REACHED = ("REACHABLE", "WITNESS_REPLAYED")
UNDECIDED = ("INCONCLUSIVE", "NO_WITNESS_WITHIN_BUDGET")


@unittest.skipUnless(READY, SKIP_REASON)
class RealL1(ScanCase):
    fixtures = False

    def setUp(self) -> None:
        super().setUp()
        target = self.tree.root / "docs" / "example-l1"
        shutil.copytree(L1, target)
        (self.tree.root / "runs" / "example-l1").mkdir(parents=True)
        for name, tb in (("command_unit", "tb_command_unit"), ("guarded_unit", "tb_guarded_unit"),
                         ("guarded_unit_functional", "tb_guarded_unit")):
            process = subprocess.run(
                [KIRIMASIM, "--state=4", "--top=tb", f"--coverage=runs/example-l1/{name}.json",
                 f"--result=runs/example-l1/{name}-result.json", f"docs/example-l1/{name}.sv",
                 f"docs/example-l1/{tb}.sv"],
                cwd=self.tree.root, capture_output=True, text=True, timeout=300)
            self.assertEqual(process.returncode, 0, process.stderr)

    def analyze(self, plan: str) -> tuple[int, dict, dict]:
        name = plan.removesuffix(".json")
        run = self.run_unr("analyze", f"docs/example-l1/{plan}", "--out", f"out/{name}",
                           "--informal", FORK, "--kirimasim", KIRIMASIM, "--rerun-baseline")
        self.assertTrue((self.out(name) / "manifest.json").is_file(), run.stderr)
        report = json.loads((self.out(name) / "report.json").read_text(encoding="utf-8"))
        verdicts = {r["id"]: (r["verdict"], r["reason"]) for r in report["results"]}
        samples = {r["id"]: r["backends"]["informal"].get("sample") for r in report["results"]}
        return run.code, verdicts, samples

    def test_command_unit(self) -> None:
        code, verdicts, samples = self.analyze("plan-command-unit.json")
        self.assertEqual(code, 4)
        reachable = {"cu-branch-l20-else": 1, "cu-branch-l25-else": 3, "cu-branch-l38-if": 2,
                     "cu-branch-l43-if": 2, "cu-line-l24": 2, "cu-fsm-state-deny": 2,
                     "cu-fsm-arc-deny-resp": 2, "cu-fsm-arc-resp-resp": 3}
        for item, sample in reachable.items():
            self.assertEqual(verdicts[item], REACHED, item)
            self.assertEqual(samples[item], sample, item)
        for item in ("cu-line-l26-default", "cu-fsm-arc-default-idle"):
            self.assertEqual(verdicts[item], UNDECIDED, item)

    def test_guarded_unit(self) -> None:
        code, verdicts, samples = self.analyze("plan-guarded-unit.json")
        self.assertEqual(code, 4)
        self.assertEqual(verdicts, {"gu-deny": REACHED, "gu-stall": REACHED, "gu-guard": UNDECIDED,
                                    "gu-test": REACHED})
        self.assertEqual(samples["gu-stall"], 13)
        self.assertEqual(samples["gu-deny"], 2)

    def test_guarded_unit_functional_mode(self) -> None:
        # L03: under the contract !test_mode, GU_TEST is out of reach and stays undecided in U1.
        code, verdicts, samples = self.analyze("plan-guarded-unit-functional.json")
        self.assertEqual(code, 4)
        self.assertEqual(verdicts, {"gu-deny": REACHED, "gu-stall": REACHED, "gu-guard": UNDECIDED,
                                    "gu-test": UNDECIDED})
        self.assertEqual(samples["gu-stall"], 14)  # Through EXEC: one sample later than with test_mode.

    def test_guarded_unit_shallow(self) -> None:
        # The handbook's negative control: depth 8 does not reach GU_STALL, and that is no proof.
        code, verdicts, _ = self.analyze("plan-guarded-unit-shallow.json")
        self.assertEqual(code, 4)
        self.assertEqual(verdicts, {"gu-stall": UNDECIDED})

    @unittest.skipUnless(os.environ.get("NATIVE_VECTORS"), "多ビット対応の NATIVE_VECTORS を指定したときだけ")
    def test_native_vector_replay(self) -> None:
        # The original native release rejected multi-bit ports. Exercise
        # the vector-capable binary separately so legacy builds remain usable.
        self.extra_env = {"NATIVE": os.environ["NATIVE_VECTORS"]}
        for plan in ("plan-command-unit.json", "plan-guarded-unit.json", "plan-guarded-unit-functional.json"):
            with self.subTest(plan):
                self.tree.edit("docs/example-l1/" + plan,
                               lambda d: d["formal"].update(backends=["informal", "native"]))
                code, _, _ = self.analyze(plan)
                self.assertEqual(code, 4)
                report = self.documents(plan.removesuffix(".json"))["report"]
                self.assertNotIn("problem", report["analysis"]["backends"]["native"])
                reached = [r for r in report["results"] if r["verdict"] == "REACHABLE"]
                self.assertEqual(len(reached), 8 if "command" in plan else 2 if "functional" in plan else 3)
                for row in reached:
                    native = row["backends"]["native"]
                    self.assertEqual(native["witness"], "REPLAYED")
                    self.assertEqual(native["sample"], row["backends"]["informal"]["sample"])


if __name__ == "__main__":
    unittest.main()
