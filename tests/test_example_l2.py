"""L2. Compare UNR with the common exhaustive counter and queue models."""

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

from common_rtl import SharedRTL

ROOT = os.environ.get("FORMAL_TESTS")
READY = (ROOT and (Path(ROOT) / "oracle.py").is_file()
         and all(os.access(os.environ.get(name, ""), os.X_OK) for name in ("FORK", "KIRIMASIM", "NATIVE_VECTORS")))

# Run the trusted checkout's oracle in its own interpreter so its sibling
# imports do not depend on (or shadow) the names used by UNR's test suite.
REFERENCE = """
import json, oracle, sys
name, depth = sys.argv[1:]
top, flags = {**oracle.VECTOR_CASES, **oracle.fifo_model.CASES}[name]
inputs = {k: oracle.width(top, k) for k in oracle.INPUTS[top]}
print(json.dumps([top, flags, inputs, oracle.COVERS[top], oracle.reference(top, flags, int(depth))]))
"""


@unittest.skipUnless(READY, "未実施: FORMAL_TESTS、FORK、KIRIMASIM、NATIVE_VECTORS を指定")
class RealL2(SharedRTL):
    def exercise(self, name, depth):
        ref = subprocess.run([sys.executable, "-E", "-s", "-B", "-c", REFERENCE, name, str(depth)],
                             cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(ref.returncode, 0, ref.stderr)
        top, flags, inputs, goals, (status, first) = json.loads(ref.stdout)
        source = "".join(f"`define {flag} 1\n" for flag in flags)
        source += (Path(ROOT) / "rtl" / (top + ".sv")).read_text(encoding="utf-8")
        plan = self.measure(top, source, inputs, goals, depth)
        self.extra_env = {"NATIVE": os.environ["NATIVE_VECTORS"]}
        (self.tree.root / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        folder = f"{name}-{depth}"
        run = self.run_unr("analyze", "plan.json", "--out", f"out/{folder}", "--rerun-baseline")
        self.assertEqual(run.code, 0 if all(g in first for g in goals) else 4, run.stdout + run.stderr)
        docs = self.documents(folder)
        self.assertEqual(docs["review"]["candidates"], [])
        rows = docs["report"]["results"]
        self.assertEqual([r["id"] for r in rows], goals)
        for row in rows:
            goal = row["id"]
            self.assertEqual(row["scan"], "MISS")
            if goal not in first:
                self.assertEqual((row["verdict"], row["reason"]), ("INCONCLUSIVE", "NOT_REACHED_WITHIN_DEPTH"))
                self.assertEqual(row["backends"]["native"]["status"], "NOT_REACHED")
                self.assertEqual(row["backends"]["informal"]["status"], "INCONCLUSIVE")
                continue
            self.assertEqual(row["verdict"], "REACHABLE", row)
            for backend in ("informal", "native"):
                detail = row["backends"][backend]
                self.assertEqual((detail["sample"], detail["witness"]), (first[goal], "REPLAYED"))
        violations = {label: t for label, t in first.items() if label.startswith("ap_")}
        self.assertEqual(status == "FAILED", bool(violations))
        found = sorted((f["backend"], f["id"], f["sample"]) for f in docs["report"]["analysis"]["findings"])
        expected = sorted((b, label, t) for b in ("informal", "native") for label, t in violations.items())
        self.assertEqual(found, expected)
        return first

    def test_counter(self):
        for name in ("count_ok", "count_sat", "count_hold", "count_both"):
            with self.subTest(case=name):
                self.assertEqual(self.exercise(name, 6)["cp_wrap"], 4)

    def test_vectors(self):
        for name in ("add_ok", "add_xor", "sign_ok", "sign_zero", "asc_ok", "asc_reverse",
                     "patch_ok", "patch_clear", "wide_ok", "wide_truncate"):
            with self.subTest(case=name):
                self.exercise(name, 5)

    def test_occupancy(self):
        for slots in (1, 3):
            for suffix in ("ok", "over", "swap"):
                name = f"fifo{slots}_{suffix}"
                with self.subTest(case=name):
                    self.assertEqual(self.exercise(name, 6)["cp_swap"], slots + 1)

    def test_data(self):
        for name, sample in (("queue1_ok", 8), ("queue3_ok", 5)):
            with self.subTest(case=name):
                self.assertNotIn("cp_repeat", self.exercise(name, sample))
                self.assertEqual(self.exercise(name, sample + 1)["cp_repeat"], sample)

    def test_order(self):
        self.assertEqual(self.exercise("queue3_order", 6)["ap_data"], 4)
