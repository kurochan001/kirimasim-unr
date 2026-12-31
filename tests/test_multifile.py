"""UNR #12. Keep each RTL source and compilation unit through search and replay."""

from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

from kirimasim_unr import replay
from support import ScanCase, sha256_file

SIM = os.environ.get("KIRIMASIM", "")
GENERATOR = os.environ.get("UNR_TARGETS", "")
NATIVE = os.environ.get("NATIVE_MULTIFILE", "")

CHILD = """module qualify(input logic a, b, output logic y);
  assign y = a && b;
endmodule
"""
PARENT = """module request_log(input logic clk, req, data);
  wire allow;
  logic seen = 0;
  qualify gate(req, data, allow);
  always_ff @(posedge clk) if (allow) seen <= 1'b1;
endmodule
"""
TB = """module tb;
  logic clk = 0, req = 1, data = 0;
  request_log dut(.*);
  initial begin
    data = $test$plusargs("high");
    repeat (2) begin #1 clk = 1; #1 clk = 0; end
    $finish;
  end
endmodule
"""


@unittest.skipUnless(os.access(SIM, os.X_OK) and os.access(GENERATOR, os.X_OK), "本体と生成器が必要です")
class MultiFile(ScanCase):
    fixtures = False

    def measure(self, *, single=False, reverse=False, child=CHILD, parent=PARENT,
                child_path="qualify.sv", top_path="request_log.sv"):
        self.extra_env = {"FORK": "", "NATIVE": NATIVE}
        for name, source in ((child_path, child), (top_path, parent)):
            self.tree.path(name).parent.mkdir(parents=True, exist_ok=True)
            self.tree.path(name).write_text(source)
        self.tree.path("tb.sv").write_text(TB)
        files = [child_path, top_path]
        if reverse:
            files.reverse()
        unit = ["--single-unit"] if single else []
        self.generator = [GENERATOR, "--top-only", *unit, "request_log", "clk", *files]
        trial = subprocess.run(self.generator, cwd=self.tree.root, capture_output=True, timeout=30)
        if trial.returncode == 2 and b"usage:" in trial.stderr and b"--single-unit" not in trial.stderr:
            self.skipTest("複数ファイルの生成器が必要です")
        self.assertEqual(trial.returncode, 0, trial.stderr)
        self.tree.path("table.json").write_bytes(trial.stdout)
        for mode in ("low", "high"):
            subprocess.run([SIM, "--top=tb", "--state=4", "--code-coverage=line,branch", *unit,
                            f"--coverage={mode}.json", f"--result={mode}-result.json", *files, "tb.sv", "+" + mode],
                           cwd=self.tree.root, capture_output=True, check=True, timeout=30)
        low = self.tree.read("low.json")
        missed = [p for p in low["code"]["points"] if p["instance"] == "tb.dut" and p["count"] == 0]
        self.assertEqual({(p["kind"], p["arm"]) for p in missed}, {("line", ""), ("branch", "true")})
        self.plan = dict(schema="kirimasim-unr.plan/1", code_targets="table.json",
                         simulation=dict(top="tb", instance="tb.dut", sources=[*files, "tb.sv"],
                                         result="low-result.json", coverage="low.json"),
                         formal=dict(top="request_log", source=top_path, sources=files,
                                     compilation="single-unit" if single else "file-units",
                                     clock="clk", edge="posedge", depth=2, initial="declared_or_free",
                                     inputs=[dict(name=name, width=1) for name in ("req", "data")],
                                     assumptions=[], backends=["native"], timeout_s=30),
                         targets=[dict(id=p["kind"], kind=p["kind"], arm=p["arm"], source=p["source"],
                                       ordinal=p["ordinal"], name=p["instance"]) for p in missed],
                         code_target_runs=[dict(result="high-result.json", coverage="high.json")])
        self.tree.write("plan.json", self.plan)

    def analyze(self, name="scan"):
        return self.run_unr("analyze", "plan.json", "--out", "out/" + name)

    @unittest.skipUnless(os.access(NATIVE, os.X_OK), "複数ファイルの NATIVE_MULTIFILE が必要です")
    def test_first_edge_in_each_mode_and_order(self):
        for single in (False, True):
            for reverse in (False, True):
                with self.subTest(single=single, reverse=reverse):
                    self.measure(single=single, reverse=reverse)
                    name = f"case-{int(single)}-{int(reverse)}"
                    run = self.analyze(name)
                    self.assertEqual(run.code, 0, run.stdout + run.stderr)
                    docs = self.documents(name)
                    self.assertEqual(docs["review"]["candidates"], [])
                    analysis = docs["report"]["analysis"]
                    self.assertEqual(analysis["inspect"]["status"], "CHECKED")
                    self.assertEqual(analysis["baseline"]["more_runs"][0]["differences"], [])
                    check = analysis["targets"]["check"]
                    self.assertEqual(check["regeneration"]["status"], "CHECKED")
                    self.assertEqual(check["counts"]["status"], "CONSISTENT")
                    self.assertEqual(check["more_runs"][0]["counts"]["status"], "CONSISTENT")
                    for result in docs["report"]["results"]:
                        self.assertEqual(result["verdict"], "REACHABLE")
                        backend = result["backends"]["native"]
                        self.assertEqual((backend["sample"], backend["witness"]), (0, "REPLAYED"))
                        root = self.out(name) / backend["check"]
                        evidence = json.loads((root / "check.json").read_text())
                        self.assertEqual(evidence["reach_time"]["code_counts"], [{"edges": 1, "count": 1}])
                        for key in ("req", "data"):
                            self.assertEqual(evidence["witness"]["samples"][0][key], "1")
                        directory = root / "replay" / "replay-1"
                        self.assertEqual((directory / "dut.sv").read_text(), PARENT)
                        self.assertEqual((directory / f"source-{int(reverse)}.sv").read_text(), CHILD)
                        args = json.loads((directory / "result.json").read_text())["args"]
                        self.assertEqual("--single-unit" in args, single)
                        self.assertEqual(args[-3:-1].index("dut.sv"), int(not reverse))

    def test_no_single_file_fallback(self):
        self.measure()
        self.plan["formal"]["backends"] = ["informal"]
        self.tree.write("plan.json", self.plan)
        run = self.analyze()
        self.assertEqual(run.code, 4, run.stdout + run.stderr)
        docs = self.documents()
        self.assertEqual(docs["review"]["candidates"], [])
        for row in docs["report"]["results"]:
            self.assertEqual((row["verdict"], row["reason"]), ("UNSUPPORTED", "MULTIPLE_SOURCES_UNSUPPORTED"))

    @unittest.skipUnless(os.access(NATIVE, os.X_OK), "複数ファイルの NATIVE_MULTIFILE が必要です")
    def test_second_edge_depends_on_state_in_a_different_file_with_the_same_basename(self):
        child = CHILD.replace("logic a, b", "logic clk, a, b").replace(
            "assign y = a && b;", "logic prev = 0; always_ff @(posedge clk) prev <= a; assign y = prev && b;")
        self.measure(child=child, parent=PARENT.replace("gate(req,", "gate(clk, req,"),
                     child_path="gate/block.sv", top_path="log/block.sv")
        run = self.analyze()
        self.assertEqual(run.code, 0, run.stdout + run.stderr)
        docs = self.documents()
        self.assertEqual(docs["review"]["candidates"], [])
        for result in docs["report"]["results"]:
            engine = result["backends"]["native"]
            self.assertEqual((result["verdict"], engine["sample"]), ("REACHABLE", 1))
            info = json.loads((self.out() / engine["search"] / "invocation.json").read_text())
            self.assertEqual([s["path"] for s in info["sources"]], ["gate/block.sv", "log/block.sv"])
            self.assertEqual(info["sources"][0]["sha256"], sha256_file(self.tree.path("gate/block.sv")))
            evidence = json.loads((self.out() / engine["check"] / "check.json").read_text())
            self.assertEqual(evidence["reach_time"]["code_counts"],
                             [{"edges": 1, "count": 0}, {"edges": 2, "count": 1}])
            first, second = evidence["witness"]["samples"]
            self.assertEqual((first["req"], second["data"]), ("1", "1"))

    @unittest.skipUnless(os.access(NATIVE, os.X_OK), "複数ファイルの NATIVE_MULTIFILE が必要です")
    def test_bounded_miss_has_no_exclusion(self):
        self.measure(child=CHILD.replace("a && b", "a && !a && b"))
        self.plan["formal"]["native_budget"] = {}
        self.tree.write("plan.json", self.plan)
        run = self.analyze()
        self.assertEqual(run.code, 4, run.stdout + run.stderr)
        docs = self.documents()
        self.assertEqual(docs["review"]["candidates"], [])
        for result in docs["report"]["results"]:
            self.assertEqual((result["verdict"], result["reason"]), ("INCONCLUSIVE", "NOT_REACHED_WITHIN_DEPTH"))

    def test_incomplete_reordered_and_mixed_inputs(self):
        self.measure()
        for field, value in (("sources", ["request_log.sv"]), ("sources", ["request_log.sv", "qualify.sv"]),
                             ("source", "tb.sv"), ("compilation", "single-unit"), ("compilation", None),
                             ("sources", None), ("assumptions", ["limit"])):
            with self.subTest(field=field, value=value):
                doc = deepcopy(self.plan)
                if value is None:
                    del doc["formal"][field]
                else:
                    doc["formal"][field] = value
                self.tree.write("plan.json", doc)
                self.assert_rejected(self.analyze(), 2, "formal.")
        self.tree.write("plan.json", dict(self.plan, proof={"routes": ["certificate"], "timeout_s": 10}))
        self.assert_rejected(self.analyze(), 2)
        self.tree.write("plan.json", self.plan)
        original = self.tree.read("table.json")
        for key, value in (("compilation", "single-unit"), ("sources", original["sources"][::-1]),
                           ("sources", original["sources"][1:]), ("source_index", False), ("source_index", 0),
                           ("source_index", 1.0), ("path", "./qualify.sv"), ("sha256", "0" * 64)):
            with self.subTest(key=key, value=value):
                table = deepcopy(original)
                if key in ("path", "sha256"):
                    table["sources"][0][key] = value
                elif key == "source_index":
                    table["targets"][0][key] = value
                else:
                    table[key] = value
                self.tree.write("table.json", table)
                self.assert_rejected(self.analyze(), 2, "対応表")

    def test_child_change_invalidates_identical_parent_rows(self):
        self.measure()
        self.assertEqual(self.scan("before", "plan.json").code, 0)
        original = self.tree.read("table.json")
        # Changed only when req=0. Neither baseline would distinguish the two functions by counts.
        self.tree.path("qualify.sv").write_text(CHILD.replace("a && b", "!a || b"))
        self.assert_rejected(self.analyze(), 2, "SHA-256")
        fresh = subprocess.check_output(self.generator, cwd=self.tree.root, timeout=30)
        self.assertEqual(json.loads(fresh)["targets"], original["targets"])
        self.tree.path("table.json").write_bytes(fresh)
        self.assertEqual(self.scan("after", "plan.json").code, 0)
        for key in ("model_key", "run_key"):
            before, after = (self.documents(d)["points"]["points"][0][key] for d in ("before", "after"))
            self.assertNotEqual(before, after)
        self.plan["formal"]["backends"] = ["informal"]
        self.tree.write("plan.json", self.plan)
        self.assert_rejected(self.analyze(), 2, "基準再実行")

    def test_changed_condition_even_if_observed_counts_would_agree(self):
        self.measure()
        self.plan["formal"]["backends"] = ["informal"]
        self.tree.write("plan.json", self.plan)
        raw = self.tree.path("table.json").read_bytes()
        self.assertIn(b"(allow)", raw)
        self.tree.path("table.json").write_bytes(raw.replace(b"(allow)", b"(data)"))
        self.assert_rejected(self.analyze(), 2, "再生成")

    def test_missing_or_wrong_name_in_each_measurement(self):
        self.measure()
        for mode in ("low", "high"):
            path = self.tree.path(mode + ".json")
            result = self.tree.path(mode + "-result.json")
            original, record = path.read_bytes(), result.read_bytes()
            for name in ("", "qualify.sv", "somewhere/request_log.sv"):
                with self.subTest(mode=mode, name=name):
                    coverage = json.loads(original)
                    names = coverage["sources"]
                    names[names.index("request_log.sv")] = name
                    self.tree.write(path.name, coverage)
                    doc = json.loads(record)
                    doc["files"]["coverage_sha256"] = [sha256_file(path)]
                    self.tree.write(result.name, doc)
                    self.assert_rejected(self.analyze(), 2, "親")
            path.write_bytes(original)
            result.write_bytes(record)

    def test_additional_run_must_reproduce(self):
        self.measure()
        self.plan["formal"]["backends"] = ["informal"]
        self.tree.write("plan.json", self.plan)
        result = self.tree.read("high-result.json")
        result["args"][-1] = "+low"
        self.tree.write("high-result.json", result)
        self.assert_rejected(self.analyze(), 2, "基準再実行")

    def test_different_coverage_roots_and_plan_file_numbers(self):
        self.measure(reverse=True)
        self.plan["formal"]["backends"] = ["informal"]
        # Plan snapshot, generator order and the simulator's table are independent.
        self.plan["simulation"]["source_names"] = ["qualify.sv", "tb.sv", "request_log.sv"]
        for target in self.plan["targets"]:
            target["source"][0] = 2
        self.tree.write("plan.json", self.plan)
        args = self.tree.read("high-result.json")["args"]
        subprocess.run([SIM, "--coverage-root=..", *args], cwd=self.tree.root,
                       capture_output=True, check=True, timeout=30)
        self.assertIn("work/request_log.sv", self.tree.read("high.json")["sources"])
        run = self.analyze()
        self.assertEqual(run.code, 4, run.stdout + run.stderr)
        analysis = self.documents()["report"]["analysis"]
        self.assertEqual(analysis["targets"]["check"]["status"], "CHECKED")
        self.assertEqual(analysis["baseline"]["more_runs"][0]["differences"], [])

    def test_no_search_needed_still_checks_both_runs(self):
        self.measure()
        self.plan["simulation"].update(coverage="high.json", result="high-result.json")
        self.plan["code_target_runs"] = [dict(coverage="low.json", result="low-result.json")]
        self.tree.write("plan.json", self.plan)
        run = self.analyze()
        self.assertEqual(run.code, 0, run.stdout + run.stderr)
        docs = self.documents()
        self.assertEqual(docs["report"]["analysis"]["backends"], {})
        self.assertEqual(docs["report"]["analysis"]["targets"]["check"]["runs"], 2)
        self.assertEqual(docs["review"]["candidates"], [])

    @unittest.skipUnless(os.access(NATIVE, os.X_OK), "複数ファイルの NATIVE_MULTIFILE が必要です")
    def test_missing_replay_never_confirms_an_input(self):
        self.measure()
        shim = self.tree.path("skip-replay")
        shim.write_text(f"""#!{sys.executable}
import os, sys
if '--wave=wave.vcd' in sys.argv:
    sys.exit(0)
os.execv({SIM!r}, [{SIM!r}, *sys.argv[1:]])
""")
        shim.chmod(0o755)
        self.extra_env["KIRIMASIM"] = str(shim)
        run = self.analyze()
        self.assertEqual(run.code, 3, run.stdout + run.stderr)
        docs = self.documents()
        self.assertEqual(docs["review"]["candidates"], [])
        for result in docs["report"]["results"]:
            self.assertEqual(result["reason"], "REPLAY_FAILED")

    @unittest.skipUnless(os.access(NATIVE, os.X_OK), "複数ファイルの NATIVE_MULTIFILE が必要です")
    def test_backend_that_does_not_confirm_units(self):
        self.measure(single=True)
        shim = self.tree.path("checker")
        shim.write_text(f"""#!{sys.executable}
import json, subprocess, sys
from pathlib import Path
rc = subprocess.call([{NATIVE!r}, *sys.argv[1:]])
path = Path(sys.argv[4]) / 'report.json'
doc = json.loads(path.read_bytes())
doc.pop('compilation')
path.write_text(json.dumps(doc))
sys.exit(rc)
""")
        shim.chmod(0o755)
        self.extra_env["NATIVE"] = str(shim)
        run = self.analyze()
        self.assertEqual(run.code, 4, run.stdout + run.stderr)
        docs = self.documents()
        self.assertEqual(docs["review"]["candidates"], [])
        for result in docs["report"]["results"]:
            self.assertEqual((result["verdict"], result["reason"]), ("UNSUPPORTED", "SOURCE_SET_UNCONFIRMED"))

    @unittest.skipUnless(os.access(NATIVE, os.X_OK), "複数ファイルの NATIVE_MULTIFILE が必要です")
    def test_compilation_unit_declaration_and_mixed_backends(self):
        self.measure(single=True, child="typedef logic flag_t;\n" + CHILD, parent=PARENT.replace("wire", "flag_t"))
        self.plan["formal"]["backends"] = ["informal", "native"]
        self.tree.write("plan.json", self.plan)
        run = self.analyze()
        self.assertEqual(run.code, 4, run.stdout + run.stderr)
        docs = self.documents()
        self.assertEqual(docs["review"]["candidates"], [])
        for row in docs["report"]["results"]:
            self.assertEqual((row["verdict"], row["backends"]["native"]["witness"]), ("REACHABLE", "REPLAYED"))
            self.assertEqual(row["notices"][0]["reason"], "MULTIPLE_SOURCES_UNSUPPORTED")


class ReplaySources(unittest.TestCase):
    def test_replay_needs_original_parent_and_first_edge(self):
        goal = replay.CodeGoal("branch", "", 5, 28, 0, "true", ("branch",), "dut.sv")
        row = dict(kind="branch", instance="tb.dut", source=[1, 5, 28], ordinal=0, arm="true", count=1)
        for names in (None, ["dut.sv", "other.sv"], ["dut.sv", "dut.sv"], ["dut.sv"]):
            run = replay.ReplayRun(1, Path("."), coverage={"sources": names, "code": {"points": [row]}})
            with self.subTest(names=names), self.assertRaises(replay.Finding) as caught:
                replay.check_code_reach_time([run], "tb", goal, 0)
            self.assertEqual(caught.exception.reason, "REPLAY_SOURCE_MISMATCH")
        with self.assertRaises(replay.Finding) as missing:
            replay.check_code_reach_time([], "tb", goal, 0)
        self.assertEqual(missing.exception.reason, "REPLAY_FAILED")
