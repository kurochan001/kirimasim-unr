"""Step 1 of the example with a real kirimasim, then S01 and S02 on its outputs.

Runs only when the environment variable KIRIMASIM names a kirimasim
executable. Otherwise every test here is skipped and reported as not run.
"""

from __future__ import annotations

import os
import subprocess
import unittest

from support import PLAN, ScanCase

KIRIMASIM = os.environ.get("KIRIMASIM", "")
SKIP_REASON = (
    "未実施: 環境変数 KIRIMASIM に kirimasim の実行ファイルを指定すると、"
    "例題の手順1を実行して確認記録と照合し、実出力で S01・S02 を確かめます"
)

# docs/example/README.md, section 確認記録 (2026-12-13).
RECORD_DESIGN = "2ccfb185e4faa153e1f02e0459244db8c4994e512126fb9152716fd6eed558b4"
DESIGN_075 = "2a58e4e488c38b35458dc2b7cd7595633b05b6016549c33c0808dc97f89dcb90"
RECORD_SUCCESSES = {"idle": {"tb.dut.cp_10": 0, "tb.dut.cp_11": 0},
                    "drive": {"tb.dut.cp_10": 1, "tb.dut.cp_11": 0}}
RECORD_SOURCES = {"tb.dut.cp_10": [0, 12, 3], "tb.dut.cp_11": [0, 13, 3]}


@unittest.skipUnless(KIRIMASIM and os.access(KIRIMASIM, os.X_OK), SKIP_REASON)
class RealExample(ScanCase):
    fixtures = False

    def setUp(self) -> None:
        super().setUp()
        for mode in ("idle", "drive"):
            process = subprocess.run(
                [KIRIMASIM, "--state=4", "--top=tb", f"--coverage=runs/example/{mode}.json",
                 f"--result=runs/example/{mode}-result.json", "docs/example/fsm.sv", "docs/example/tb.sv",
                 f"+{mode}"],
                cwd=self.tree.root, capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(process.returncode, 0, process.stderr)

    def test_step1_matches_the_run_record(self) -> None:
        designs = set()
        for mode in ("idle", "drive"):
            result = self.tree.read(f"runs/example/{mode}-result.json")
            coverage = self.tree.read(f"runs/example/{mode}.json")
            self.assertEqual((result["exit_code"], result["stage"], result["end"]["reason"]),
                             (0, "simulation", "finish"))
            self.assertEqual((coverage["schema"], coverage["definitions"]),
                             ("kirimasim.coverage/1", "functional-1"))
            rows = {r["name"]: r for r in coverage["directives"]}
            self.assertEqual(set(rows), set(RECORD_SOURCES))
            for name, row in rows.items():
                self.assertEqual(row["source"], RECORD_SOURCES[name], name)
                self.assertEqual((row["attempts"], row["successes"], row["vacuous"]),
                                 (4, RECORD_SUCCESSES[mode][name], 0), f"{mode} {name}")
            designs.add(coverage["design"])
            expected = DESIGN_075 if result["tool"]["version"] == "0.7.5" else RECORD_DESIGN
            self.assertEqual(coverage["design"], expected, mode)
        self.assertEqual(len(designs), 1, "idle と drive で design が違います")

    def test_s01_real_idle(self) -> None:
        run = self.scan()
        self.assertEqual(run.code, 0, run.stderr)
        docs = self.assert_complete(0)
        self.assertEqual(docs["report"]["scan_counts"]["MISS"], 2)
        has_digest = "coverage_sha256" in self.tree.read("runs/example/idle-result.json")["files"]
        self.assertIs(docs["report"]["simulation"]["coverage_sha256_verified"], has_digest)

    def test_s02_real_drive(self) -> None:
        self.tree.use_mode("drive")
        run = self.scan()
        self.assertEqual(run.code, 0, run.stderr)
        results, _ = self.by_id(self.assert_complete(0, plan=PLAN))
        self.assertEqual((results["state_10"]["scan"], results["state_11"]["scan"]), ("HIT", "MISS"))


if __name__ == "__main__":
    unittest.main()
