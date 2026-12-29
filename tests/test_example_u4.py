"""U4b/c reference observations. Named covers are independent controls for the code counters."""

from collections import Counter
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import unittest

from kirimasim_unr import replay, vcd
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
# Every point of the DUT's one expression and one state register. What TERMS and STATES leave out counts 0.
OUTCOMES = ("true", "false", "true-masked", "false-masked", "unknown")
ARMS = {
    ("expression", 5, 14): [f"{outcome}@{term}" for term in (0, 1) for outcome in OUTCOMES] + ["skipped@1"],
    ("fsm", 2, 15): ["state@0", "state@1", "state@2", "state@3", "state@unknown",
                     "arc@0-1", "arc@1-2", "arc@2-0", "arc@2-1", "arc@3-0", "arc@other"],
}


@unittest.skipUnless(os.access(SIM, os.X_OK), "未実施: KIRIMASIM にシミュレータを指定")
class Reference(ScanCase):
    fixtures = False

    def setUp(self):
        super().setUp()
        shutil.copytree(REPO / "docs/example-u4", self.tree.root / "docs/example-u4")
        self.runs = self.tree.root / "runs/example-u4"
        self.runs.mkdir()

    def simulate(self, mode: str, *options: str):
        result = subprocess.run(
            [SIM, "--top=tb", "--state=4", *options, f"--coverage=runs/example-u4/{mode}.json",
             f"--result=runs/example-u4/{mode}-result.json", "docs/example-u4/ring.sv", "docs/example-u4/tb.sv",
             f"+{mode}"], cwd=self.tree.root, capture_output=True, text=True, timeout=120)
        kinds = re.search(r"--code-coverage needs one list of distinct kinds from (.*)", result.stderr)
        if kinds and "expression" not in kinds[1]:
            self.skipTest("この kirimasim は式と FSM を計測しません（P12 M4・M5 は 0.7.1 以降）")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads((self.runs / f"{mode}.json").read_bytes())

    def test_reference_waveforms(self):
        for mode in TERMS:
            with self.subTest(mode=mode):
                doc = self.simulate(mode)
                hits = {row["name"].split(".")[-1]: row["successes"] for row in doc["directives"] if row["successes"]}
                self.assertEqual(hits, {"drive": DRIVE, "idle": {"cp_skipped": 4}, "unknown": {}}[mode])
                self.check_wave(mode)

    def test_code_counters(self):
        # The simulator's own counters (P12 M4 and M5) against the documented counts, then through scan.
        for mode in TERMS:
            doc = self.simulate(mode, "--code-coverage=expression,fsm")
            self.assertEqual(doc["code"]["definitions"], "code-4", mode)
            ring = doc["sources"].index("docs/example-u4/ring.sv")
            counts = TERMS[mode] | STATES[mode]
            expected = {(kind, ring, line, column, arm): counts.get(arm, 0)
                        for (kind, line, column), arms in ARMS.items() for arm in arms}
            points = [p for p in doc["code"]["points"] if p["instance"] == "tb.dut"]
            self.assertEqual({(p["kind"], *p["source"], p["arm"]): p["count"] for p in points}, expected, mode)
            self.assertEqual(len(points), len(expected), mode)
            self.check_scan(mode, points)

    def test_mixed_terms_and_updates(self):
        # Exercise both possible RHS values with X and Z at the left of &&.
        # Only a known 1 advances the FSM. A hold never increments a state.
        rng = random.Random(20261230)
        for alphabet in ("01", "01xz"):
            sequence = list(alphabet) + [rng.choice(alphabet) for _ in range(128)]
            bench = self.tree.root / "docs/example-u4/tb.sv"
            stimulus = "".join(f"    en = 1'b{en}; #5 clk = 1; #5 clk = 0;\n" for en in sequence)
            bench.write_text("module tb; logic clk = 0, en; ring dut(.*);\n  initial begin\n" +
                             stimulus + "    $finish;\n  end\nendmodule\n")
            doc = self.simulate("mixed", "--code-coverage=expression,fsm")
            expected = {arm: 0 for arms in ARMS.values() for arm in arms}
            expected["state@0"] = 1
            q = 0
            for en in sequence:
                if en == "0":
                    left, right = "false", "skipped"
                elif en == "1":
                    left, right = ("true", "true") if q == 1 else ("true-masked", "false")
                    after = (q + 1) % 3
                    expected[f"state@{after}"] += 1
                    expected[f"arc@{q}-{after}"] += 1
                    q = after
                else:
                    left, right = "unknown", "true-masked" if q == 1 else "false"
                expected[f"{left}@0"] += 1
                expected[f"{right}@1"] += 1
            points = [p for p in doc["code"]["points"] if p["instance"] == "tb.dut"]
            self.assertEqual(len(points), len(expected))
            self.assertEqual({p["arm"]: p["count"] for p in points}, expected)
            hits = {r["name"].split(".")[-1]: r["successes"] for r in doc["directives"]}
            self.assertEqual(hits["cp_skipped"], expected["skipped@1"])
            self.assertEqual(hits["cp_rhs_true"], expected["true@1"])
            self.assertEqual(hits["cp_rhs_false"], expected["true-masked@0"])
            for arc in ("01", "12", "20", "21"):
                self.assertEqual(hits[f"cp_arc_{arc}"], expected[f"arc@{arc[0]}-{arc[1]}"])
            if alphabet == "01":
                self.assertEqual(hits["cp_rhs_false"], expected["false@1"])
            else:
                # A two-state monitor would undercount this arm, so cannot justify a proof.
                self.assertGreater(expected["false@1"], hits["cp_rhs_false"])
                self.assertGreater(expected["true-masked@1"], 0)

    def test_expression_only_with_coverage_root(self):
        # K1 and M4 together: filenames relative to the given root, code-3 without FSM.
        for mode, expected in TERMS.items():
            with self.subTest(mode):
                doc = self.simulate(mode, "--code-coverage=expression", "--coverage-root=docs/example-u4")
                self.assertEqual(doc["code"]["definitions"], "code-3")
                points = [p for p in doc["code"]["points"] if p["instance"] == "tb.dut"]
                self.assertEqual({doc["sources"][p["source"][0]] for p in points}, {"ring.sv"})
                self.assertEqual({p["arm"]: p["count"] for p in points},
                                 {arm: expected.get(arm, 0) for arm in ARMS["expression", 5, 14]})
                self.check_scan(mode, points)

    def check_scan(self, mode: str, points: list):
        plan = "docs/example-u4/plan-code.json"
        doc = self.tree.read(PLAN)
        doc["simulation"].update(result=f"../../runs/example-u4/{mode}-result.json",
                                 coverage=f"../../runs/example-u4/{mode}.json")
        doc["targets"] = [{"id": f"p{i}", "kind": p["kind"], "name": "tb.dut", "source": p["source"],
                           "ordinal": p["ordinal"], "arm": p["arm"]} for i, p in enumerate(points)]
        self.tree.write(plan, doc)
        run = self.scan(out=mode, plan=plan)
        self.assertEqual(run.code, 0, mode + run.stderr)
        rows = self.assert_complete(0, mode, plan)["points"]["points"]
        self.assertEqual([(r["scan"], r["counters"]) for r in rows],
                         [("HIT" if p["count"] else "MISS", {"count": p["count"]}) for p in points], mode)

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

    def check_measured_witness(self, points, label, sample, tool, result):
        # Link only these independent, hand-derived reference conditions to
        # the counters. A proof about a label does not justify excluding a bin.
        expected = {"cp_rhs_false": ("false@1", "true-masked@0"), "cp_rhs_true": ("true@1", "true@0"),
                    "cp_arc_01": ("arc@0-1", "state@1"), "cp_arc_12": ("arc@1-2", "state@2"),
                    "cp_arc_20": ("arc@2-0",)}
        check = self.out("ref") / result["check"]
        record = json.loads((check / "check.json").read_bytes())
        tb = record["testbench_top"]
        runs = []
        for prefix in record["replays"]:
            src = check / "replay" / prefix["directory"]
            dest = self.runs / f"prefix-{tool}-{label}-{prefix['edges']}"
            dest.mkdir()
            for name in ("dut.sv", "tb.sv"):
                shutil.copyfile(src / name, dest / name)
            measured = subprocess.run([SIM, f"--top={tb}", "--state=4", "--fail-on-error",
                                       "--code-coverage=expression,fsm", "--coverage=recheck.json", "dut.sv", "tb.sv"],
                                      cwd=dest, capture_output=True, timeout=30)
            self.assertEqual(measured.returncode, 0, measured.stderr)
            cov = json.loads((dest / "recheck.json").read_bytes())
            runs.append(replay.ReplayRun(prefix["edges"], dest, coverage=cov))
        self.assertEqual([r.edges for r in runs], [sample, sample + 1] if sample else [1])
        for arm in expected[label]:
            point, = [p for p in points if p["arm"] == arm and p["instance"] == "tb.dut"]
            goal = replay.CodeGoal(point["kind"], "", *point["source"][1:], point["ordinal"], arm,
                                   ("expression", "fsm"))
            counts = replay.check_code_reach_time(runs, tb, goal, sample)["code_counts"]
            self.assertEqual([r["count"] for r in counts], [0, 1] if sample else [1], (label, arm))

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

    @unittest.skipUnless(os.access(FORK, os.X_OK) and os.access(NATIVE, os.X_OK),
                         "未実施: FORK、NATIVE_VECTORS を指定")
    def test_measured_first_hits(self):
        points = self.simulate("drive", "--code-coverage=expression,fsm")["code"]["points"]
        self.tree.edit(PLAN, lambda d: d.pop("proof"))
        self.simulate("idle")
        run = self.run_unr("analyze", PLAN, "--out", "out/ref", "--rerun-baseline", "--native", NATIVE)
        self.assertEqual(run.code, 4, run.stdout + run.stderr)
        docs = self.documents("ref")
        rows = {r["id"]: r for r in docs["report"]["results"]}
        for label in ("cp_arc_21", "cp_state_3"):
            self.assertEqual(rows[label]["verdict"], "INCONCLUSIVE")
        self.assertEqual(docs["review"]["candidates"], [])
        for label, sample in SAMPLES.items():
            for tool in ("informal", "native"):
                with self.subTest(label=label, backend=tool):
                    self.check_measured_witness(points, label, sample, tool, rows[label]["backends"][tool])
