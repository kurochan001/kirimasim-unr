"""U4b/c reference observations. Named covers are independent controls for the future code counters."""

from collections import Counter
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest

from kirimasim_unr import vcd
from support import REPO, ScanCase

SIM = os.environ.get("KIRIMASIM", "")
NATIVE = os.environ.get("NATIVE_VECTORS", "")
FORK = os.environ.get("FORK", "")
PROOF = os.environ.get("PROOF_TOOLS", "")
PLAN = "docs/example-u4/plan.json"
SAMPLES = {"cp_rhs_false": 0, "cp_rhs_true": 1, "cp_arc_01": 0, "cp_arc_12": 1, "cp_arc_20": 2}
DRIVE = {"cp_rhs_false": 3, "cp_rhs_true": 1, "cp_arc_01": 2, "cp_arc_12": 1, "cp_arc_20": 1}
TERMS = {
    "drive": {"true@0": 1, "true-masked@0": 3, "true@1": 1, "false@1": 3},
    "idle": {"false@0": 4, "skipped@1": 4},
    "unknown": {"unknown@0": 4, "false@1": 4},
}
STATES = {
    "drive": {"state@0": 2, "state@1": 2, "state@2": 1, "arc@0-1": 2, "arc@1-2": 1, "arc@2-0": 1},
    "idle": {"state@0": 1},
    "unknown": {"state@0": 1},
}


@unittest.skipUnless(os.access(SIM, os.X_OK), "未実施: KIRIMASIM にシミュレータを指定")
class Reference(ScanCase):
    fixtures = False

    def setUp(self):
        super().setUp()
        shutil.copytree(REPO / "docs/example-u4", self.tree.root / "docs/example-u4")
        self.runs = self.tree.root / "runs/example-u4"
        self.runs.mkdir()

    def simulate(self, mode: str):
        result = subprocess.run(
            [SIM, "--top=tb", "--state=4", f"--coverage=runs/example-u4/{mode}.json",
             f"--result=runs/example-u4/{mode}-result.json", "docs/example-u4/ring.sv", "docs/example-u4/tb.sv",
             f"+{mode}"], cwd=self.tree.root, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads((self.runs / f"{mode}.json").read_bytes())

    def test_reference_waveforms(self):
        for mode in TERMS:
            with self.subTest(mode=mode):
                doc = self.simulate(mode)
                hits = {row["name"].split(".")[-1]: row["successes"] for row in doc["directives"] if row["successes"]}
                self.assertEqual(hits, {"drive": DRIVE, "idle": {"cp_skipped": 4}, "unknown": {}}[mode])
                self.check_wave(mode)

    def check_wave(self, mode: str):
        # For this circuit q changes only at a posedge. Include the settled
        # initial slot once, then sample after all updates at each edge.
        result = subprocess.run(
            [SIM, "--top=tb", "--state=4", f"--wave=runs/example-u4/{mode}.vcd", "--wave-scope=tb.dut",
             "docs/example-u4/ring.sv", "docs/example-u4/tb.sv", f"+{mode}"],
            cwd=self.tree.root, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        wave = vcd.parse((self.runs / f"{mode}.vcd").read_text(encoding="utf-8"))
        codes = {v.name: v.code for v in wave.scope_vars(("tb", "dut"))}
        edges = [t for t in wave.change_times(codes["clk"]) if wave.value_at(codes["clk"], t) == "1"]
        self.assertEqual(len(edges), 4)
        q = codes["q"]
        self.assertEqual(wave.value_at(q, 0), "00")
        terms, states = Counter(), Counter({"state@0": 1})
        for time in edges:
            en = wave.value_before(codes["en"], time)
            before, after = int(wave.value_before(q, time), 2), int(wave.value_at(q, time), 2)
            if before != after:
                states[f"state@{after}"] += 1
                states[f"arc@{before}-{after}"] += 1
            self.assertEqual(wave.value_at(codes["ready"], time), "1" if en == "1" and before == 1 else "0")
            if en == "0":
                terms.update(("false@0", "skipped@1"))
            elif en == "1":
                terms.update(("true@0", "true@1") if before == 1 else ("true-masked@0", "false@1"))
            else:
                self.assertEqual((en, before), ("x", 0))
                terms.update(("unknown@0", "false@1"))
        self.assertEqual(terms, TERMS[mode])
        self.assertEqual(states, STATES[mode])

    @unittest.skipUnless(os.access(FORK, os.X_OK) and os.access(NATIVE, os.X_OK) and Path(PROOF).is_dir() and PROOF,
                         "未実施: FORK、NATIVE_VECTORS、PROOF_TOOLS を指定")
    def test_reference_goals(self):
        self.simulate("idle")
        run = self.run_unr("analyze", PLAN, "--out", "out/ref", "--rerun-baseline", "--native", NATIVE)
        self.assertEqual(run.code, 0, run.stdout + run.stderr)
        docs = self.documents("ref")
        rows = {r["id"]: r for r in docs["report"]["results"]}
        self.assertEqual(rows["cp_skipped"]["reason"], "ALREADY_HIT")
        for label, sample in SAMPLES.items():
            self.assertEqual(rows[label]["verdict"], "REACHABLE", label)
            for tool in ("informal", "native"):
                result = rows[label]["backends"][tool]
                self.assertEqual((result["sample"], result["witness"]), (sample, "REPLAYED"), label)
        for label in ("cp_arc_21", "cp_state_3"):
            self.assertEqual((rows[label]["verdict"], rows[label]["proof"]["check"]), ("UNREACHABLE", "VALID"))
        self.assertEqual({c["id"] for c in docs["review"]["candidates"]}, {"cp_arc_21", "cp_state_3"})
        self.assertEqual({c["kind"] for c in docs["review"]["candidates"]}, {"cover-property"})
