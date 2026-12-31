"""Issue #10. Reach a bin only on a checked prefix of the original bench."""

from copy import deepcopy
from dataclasses import replace
from itertools import product
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

from kirimasim_unr import binsearch, coverage, procs, replay
from kirimasim_unr.errors import InputError
from kirimasim_unr.keys import model_key
from kirimasim_unr.plan import load_plan
from kirimasim_unr.scan import prepare
from support import REPO, ScanCase, sha256_file

PLAN = "docs/example-u5/plan-search.json"
SIM = os.environ.get("KIRIMASIM", "")
TOOLS = all(os.access(os.environ.get(name, ""), os.X_OK) for name in ("KIRIMASIM", "FORK", "NATIVE"))


class Example(ScanCase):
    fixtures = False

    def setUp(self):
        super().setUp()
        shutil.copytree(REPO / "docs/example-u5", self.tree.path("docs/example-u5"))
        self.tree.path("runs/example-u5").mkdir()
        for name in ("once", "once-result"):
            self.tree.write(f"runs/example-u5/{name}.json", {})

    def read(self):
        return load_plan(str(self.tree.path(PLAN)))


class Hints(Example):
    def test_threshold_is_for_one_run_and_crosses_are_simultaneous(self):
        plan = self.read()
        spec = plan.bin_search
        self.assertEqual(spec.terms("pairs_low_low"), (("en", 1), ("q", 0), ("q", 1)))
        self.assertEqual(spec.terms("pairs_low_high"), (("en", 1), ("q", 0), ("q", 0)))
        target = plan.targets[0]
        terms = spec.terms(target.id)
        self.assertEqual(len(binsearch.Goal(target, terms, 1).monitor("clk")), 1)
        self.assertIn("= 1'd0", binsearch.Goal(target, terms, 2).monitor("clk")[0])
        self.assertIn("!= 2'd2", binsearch.Goal(target, terms, 3).monitor("clk")[1])

    def test_reject_ambiguous_unsafe_or_incompatible_hints(self):
        original = self.tree.read(PLAN)
        for name, edit in (
            ("other-sample", lambda d: d["bin_search"].update(sample="after_posedge")),
            ("shallow", lambda d: d["bin_search"].update(stimulus_width=3)),
            ("immutable-proof-boundary", lambda d: d.update(proof={"routes": ["certificate"], "timeout_s": 20})),
            ("too-narrow-for-vector", lambda d: d["formal"]["inputs"][0].update(width=2)),
            ("no-input", lambda d: d["formal"].update(inputs=[])),
            ("instance", lambda d: d["targets"][4]["bin"]["instance"].__setitem__(4, 1)),
            ("swapped", lambda d: d["bin_search"]["crosses"]["pairs_low_high"].reverse()),
            ("same-point", lambda d: d["bin_search"]["crosses"].update(pairs_low_high=["gated_low", "gated_high"])),
            ("missing", lambda d: d["bin_search"]["conditions"].pop("inverse_high")),
            ("unknown", lambda d: d["bin_search"]["conditions"].update(other={"q": 1})),
            ("wrong-kind", lambda d: d["bin_search"]["conditions"].update(pairs_low_low={"q": 1})),
            ("invalid-name", lambda d: d["bin_search"]["conditions"].update(gated_low={"q); endmodule": 0})),
            ("bool", lambda d: d["bin_search"]["conditions"].update(gated_low={"q": True})),
            ("not-bit", lambda d: d["bin_search"]["conditions"].update(gated_low={"q": 2})),
            ("clock", lambda d: d["bin_search"]["conditions"].update(gated_low={"clk": 1})),
            ("empty", lambda d: d["bin_search"]["conditions"].update(gated_low={})),
        ):
            with self.subTest(name=name):
                self.tree.write(PLAN, original)
                self.tree.edit(PLAN, edit)
                with self.assertRaises(InputError):
                    self.read()

    def test_model_keys_bind_the_hint_but_not_depth(self):
        def key():
            plan = self.read()
            return model_key(plan, plan.targets[5], ["a" * 64])
        before = key()
        self.tree.edit(PLAN, lambda d: d["formal"].update(depth=3))
        self.assertEqual(key(), before)
        self.tree.edit(PLAN, lambda d: d["bin_search"]["conditions"]["gated_low"].pop("en"))
        self.assertNotEqual(key(), before)


class Measured(Example):
    def measure(self, *args):
        base = "runs/example-u5/once"
        run = subprocess.run([SIM, "--top=tb", "--state=4", f"--coverage={base}.json",
                              f"--result={base}-result.json", "docs/example-u5/pulse.sv",
                              "docs/example-u5/tb.sv", *args], cwd=self.tree.root, capture_output=True,
                             text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        coverage = self.tree.read(base + ".json")
        group = coverage["instances"][0]["id"]
        plan = self.tree.read(PLAN)
        for row in plan["targets"]:
            row["bin"]["instance"] = group
        self.tree.write(PLAN, plan)


@unittest.skipUnless(os.access(SIM, os.X_OK), "未実施: KIRIMASIM が必要です")
class SampleChecks(Measured):
    def sweep(self, name, *args):
        return subprocess.run([sys.executable, str(REPO / "tests/run_bin_samples.py"), PLAN, name, *args],
                              cwd=self.tree.root, capture_output=True, text=True, timeout=60,
                              env=dict(os.environ, PYTHONPATH=str(REPO), KIRIMASIM=str(Path(SIM).resolve())))

    def test_shortest_counterexample_to_a_hint_that_passes_the_baseline(self):
        self.measure("+edges=0")
        self.tree.edit(PLAN, lambda d: d["bin_search"]["conditions"]["gated_low"].update(state=1))
        result = self.sweep("bad")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("+stim=1000 +edges=1", result.stderr)
        report = self.tree.read("bad/summary.json")
        self.assertEqual(report["trials"], 3)
        failure = report["failure"]
        self.assertEqual(failure["reason"], "COUNT_MISMATCH")
        self.assertEqual(failure["measured"]["gated_low"], 1)
        self.assertEqual(failure["predicted"]["gated_low"], 0)
        self.assertTrue(self.tree.path("bad/" + failure["directory"] + "/wave.vcd").is_file())

    def test_four_state_sweep_respects_depth_and_keeps_existing_evidence(self):
        self.measure("+once")
        result = self.sweep("ok", "--four-state", "--depth", "2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = self.tree.read("ok/summary.json")
        self.assertEqual(report["trials"], 21)
        self.assertEqual(report["first"]["pairs_high_low"]["edges"], 2)
        self.assertNotIn("gated_low", report["first"])
        self.assertNotIn("failure", report)
        self.assertEqual(self.sweep("ok", "--depth", "0").returncode, 2)
        self.assertEqual(self.tree.read("ok/summary.json"), report)
        self.assertEqual(self.sweep("large", "--depth", "5").returncode, 2)
        self.assertFalse(self.tree.path("large").exists())

    def test_missing_drive_is_not_a_successful_enumeration(self):
        self.tree.edit_text("docs/example-u5/tb.sv", "en = stimulus[3-i];", "en = 0;")
        self.measure("+once")
        result = self.sweep("stuck")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.tree.read("stuck/summary.json")["failure"]["reason"], "REPLAY_MISMATCH")

    def test_limit_includes_the_width_of_every_input(self):
        self.measure("+once")
        self.tree.edit(PLAN, lambda d: d["formal"]["inputs"].append({"name": "advance", "width": 1}))
        self.tree.edit(PLAN, lambda d: d["bin_search"].update(stimulus_width=8))
        result = self.sweep("limit", "--four-state")
        self.assertEqual(result.returncode, 2)
        self.assertIn("1,024", result.stderr)
        self.assertFalse(self.tree.path("limit").exists())


@unittest.skipUnless(TOOLS, "未実施: KIRIMASIM・FORK・NATIVE が必要です")
class Witnesses(Measured):
    def analyze(self, name, code=4):
        run = self.run_unr("analyze", PLAN, "--out", "out/" + name)
        self.assertEqual(run.code, code, run.stdout + run.stderr)
        docs = self.documents(name)
        self.assertEqual(docs["review"]["candidates"], [])
        self.assertEqual(docs["report"]["exit_code"], code)
        for item in docs["manifest"]["outputs"]:
            self.assertEqual(item["sha256"], sha256_file(self.out(name) / item["path"]))
        return self.by_id(docs)[0]

    def replayed(self, name, results, key, length, threshold):
        row = results[key]
        self.assertEqual(row["verdict"], "REACHABLE", row)
        summary = row["bin_replay"]
        self.assertEqual((summary["edges"], summary["before"], summary["through"]), (length, threshold - 1, threshold))
        for backend in ("informal", "native"):
            info = row["backends"][backend]
            self.assertEqual(info["sample"], length - 1)
            self.assertEqual(info["witness"], "REPLAYED")
            path = self.out(name) / info["check"]
            check = json.loads((path / "check.json").read_text())
            if summary["backend"] == backend:
                self.assertEqual(summary["stimulus"], check["stimulus"])
            self.assertEqual(check["reach_time"], {"before": threshold - 1, "through": threshold,
                                                    "at_least": threshold})
            self.assertEqual([r["edges"] for r in check["replays"]], [length - 1, length])
            self.assertEqual([r["hits"][key] for r in check["replays"]], [threshold - 1, threshold])
            for replay in check["replays"]:
                args = replay["execution"]["argv"]
                self.assertIn("docs/example-u5/tb.sv", args)
                self.assertIn("docs/example-u5/pulse.sv", args)
                self.assertEqual(args.count(f"+stim={check['stimulus']}"), 1)
                self.assertEqual(args.count(f"+edges={replay['edges']}"), 1)
                self.assertEqual(len(replay["states"]), replay["edges"])
            if key.startswith("gated") and len(check["stimulus"]) == 4:
                self.assertEqual(check["stimulus"][:length], "1" * length)

    def test_both_checkers_reach_threshold_and_leave_equal_crosses_open(self):
        self.measure("+once")
        results = self.analyze("once")
        self.replayed("once", results, "gated_low", 3, 2)
        self.replayed("once", results, "gated_high", 4, 2)
        for key in ("pairs_low_low", "pairs_high_high"):
            self.assertEqual(results[key]["verdict"], "INCONCLUSIVE")
            self.assertEqual(results[key]["reason"], "NOT_REACHED_WITHIN_DEPTH")
        self.assertEqual(sum(row["reason"] == "ALREADY_HIT" for row in results.values()), 4)

    def test_second_instance_on_a_renamed_clock(self):
        tb = "docs/example-u5/tb.sv"
        # The first object hits gated_low at every edge. Its counters must
        # not pre-fill the selected object or contribute to its replays.
        self.tree.edit_text(tb, "observations seen;", "observations seen, other;")
        self.tree.edit_text(tb, "seen = new;", "other = new; seen = new;")
        self.tree.edit_text(tb, "seen.sample(en,", "other.sample(1, 0, 1); seen.sample(en,")
        self.tree.path(tb).write_text(self.tree.path(tb).read_text().replace("clk", "tick")
                                     .replace("pulse dut(.*)", "pulse dut(.clk(tick), .en(en), .q(q))"))
        self.measure("--single-unit", "+once")
        cov = self.tree.read("runs/example-u5/once.json")
        first, second = [i["id"] for i in cov["instances"]]
        self.assertNotEqual(first, second)
        self.assertEqual([p["hits"] for p in cov["points"] if p["point"] == p["bin"] == 0], [4, 1])

        def select(plan):
            for row in plan["targets"]:
                row["bin"]["instance"] = second

        self.tree.edit(PLAN, select)
        run = self.run_unr("analyze", PLAN, "--rerun-baseline", "--out", "out/second")
        self.assertEqual(run.code, 4, run.stdout + run.stderr)
        docs = self.documents("second")
        self.assertEqual(docs["report"]["analysis"]["baseline"]["bin_search"]["catalog"]["status"], "CHECKED")
        self.replayed("second", self.by_id(docs)[0], "gated_low", 3, 2)

    def test_check_baseline_rejects_a_condition_hiding_a_witness(self):
        self.measure("+once")
        run = self.run_unr("analyze", PLAN, "--rerun-baseline", "--out", "out/valid")
        self.assertEqual(run.code, 4, run.stderr)
        self.assertIn("+stim=1111 +edges=4", run.stdout)
        summary = self.documents("valid")["report"]["analysis"]["baseline"]["bin_search"]
        self.assertEqual(summary["edges"], 4)
        self.assertEqual(summary["hits"]["gated_high"], 1)
        self.assertEqual(summary["hits"]["pairs_low_high"], 1)
        self.tree.edit(PLAN, lambda d: d["bin_search"]["conditions"]["gated_high"].update(en=0))
        run = self.run_unr("analyze", PLAN, "--rerun-baseline", "--out", "out/wrong")
        self.assert_rejected(run, 2, "基準再実行", "gated_high", out="wrong")

    def test_cross_component_order_checked_against_constructor(self):
        self.measure("+once")
        run = self.run_unr("analyze", PLAN, "--rerun-baseline", "--out", "out/catalog")
        self.assertEqual(run.code, 4, run.stdout + run.stderr)
        docs = self.documents("catalog")
        catalog = docs["report"]["analysis"]["baseline"]["bin_search"]["catalog"]
        self.assertEqual(catalog["status"], "CHECKED", catalog)
        self.assertEqual(catalog["design"], self.tree.read("runs/example-u5/once.json")["design"])
        self.assertEqual(catalog["crosses"]["pairs_high_low"], {"points": [0, 1], "index": 2})
        self.assertIn("evidence/baseline/catalog.sir", [x["path"] for x in docs["manifest"]["outputs"]])
        # Reversing the two low bins changes neither the name nor the
        # conjunction. No input, including an exhaustive sweep, exposes it.
        self.tree.edit(PLAN, lambda d: d["bin_search"]["crosses"]["pairs_low_low"].reverse())
        run = self.run_unr("analyze", PLAN, "--rerun-baseline", "--out", "out/wrong-index")
        self.assert_rejected(run, 2, "pairs_low_low", "項目順", out="wrong-index")

    def test_three_points_in_cross_order_can_hit_before_the_gated_threshold(self):
        self.tree.edit_text("docs/example-u5/tb.sv", "pairs: cross gated, inverse;",
                            "flag: coverpoint enable { bins low = {0}; bins high = {1}; }\n"
                            "    pairs: cross inverse, flag, gated;")

        def triple(plan):
            targets = plan["targets"]
            flag = deepcopy(targets[3])
            flag.update(id="flag_high", source=[0, 16, 5])
            flag["bin"].update(label="flag", point=2)
            cross = targets[4]
            cross.update(id="triple", source=[0, 17, 5])
            cross["bin"].update(name="<low,high,high>", point=3, index=3)
            targets[4:] = [flag, cross]
            spec = plan["bin_search"]
            spec["conditions"]["flag_high"] = {"en": 1}
            spec["crosses"] = {"triple": ["inverse_low", "flag_high", "gated_high"]}

        self.tree.edit(PLAN, triple)
        self.measure("+edges=0")
        run = self.run_unr("analyze", PLAN, "--rerun-baseline", "--out", "out/triple")
        self.assertEqual(run.code, 0, run.stdout + run.stderr)
        docs = self.documents("triple")
        catalog = docs["report"]["analysis"]["baseline"]["bin_search"]["catalog"]
        self.assertEqual(catalog["crosses"], {"triple": {"points": [1, 2, 0], "index": 3}})
        self.replayed("triple", self.by_id(docs)[0], "triple", 2, 1)
        self.replayed("triple", self.by_id(docs)[0], "gated_high", 4, 2)

    def test_unrelated_or_missing_dump_is_not_cross_evidence(self):
        self.measure("+once")
        shim = self.tree.path("sim")
        for name, cmd in [("missing", "sys.exit(2)"),
                          ("different", "sys.stdout.buffer.write(subprocess.check_output("
                           "[real, *sys.argv[1:]]).replace(b'timePrecision=-9', b'timePrecision=-8') + b'\\n')")]:
            shim.write_text(f"""#!{sys.executable}
import os, subprocess, sys
real = {SIM!r}
if "--dump-sir=1" in sys.argv:
    {cmd}
    sys.exit(0)
os.execv(real, [real, *sys.argv[1:]])
""")
            shim.chmod(0o755)
            self.extra_env = {"KIRIMASIM": str(shim)}
            run = self.run_unr("analyze", PLAN, "--rerun-baseline", "--out", "out/" + name)
            self.assertEqual(run.code, 4, run.stdout + run.stderr)
            docs = self.documents(name)
            catalog = docs["report"]["analysis"]["baseline"]["bin_search"]["catalog"]
            self.assertEqual(catalog["status"], "UNAVAILABLE")
            self.assertIn("失敗" if name == "missing" else "一致しません", catalog["message"])
            self.assertNotIn("crosses", catalog)
            self.replayed(name, self.by_id(docs)[0], "gated_high", 4, 2)

    def test_all_four_state_prefixes_match_the_actual_bin_and_cross_counters(self):
        self.measure("+once")
        prep = prepare(str(self.tree.path(PLAN)))
        model = binsearch.build(prep, prep.dut.data.decode(), prep.points)
        base = "runs/example-u5/prefix"
        cov = replace(prep.plan.coverage, path=self.tree.path(base + ".json"), text=base + ".json")
        for length in range(5):
            for bits in product("01xz", repeat=length):
                word = "".join(bits)
                with self.subTest(word=word):
                    run = subprocess.run([SIM, "--top=tb", "--state=4", f"--coverage={base}.json",
                                          f"--result={base}-result.json", "--wave=wave.vcd", "--wave-scope=tb.dut",
                                          "docs/example-u5/pulse.sv", "docs/example-u5/tb.sv",
                                          "+stim=" + word.ljust(4, "0"), f"+edges={length}"],
                                         cwd=self.tree.root, capture_output=True, text=True, timeout=30)
                    self.assertEqual(run.returncode, 0, run.stderr)
                    file = coverage.read_input("coverage", "prefix", cov)
                    self.assertTrue(coverage.verify_coverage_digest(self.tree.read(base + "-result.json"),
                                                                    cov.text, file.sha256))
                    measured = coverage.check_coverage(file)
                    self.assertEqual(measured.design, prep.coverage.design)
                    points, _ = coverage.classify(prep.plan, measured)
                    case = replace(model, prep=replace(prep, points=points))
                    summary = binsearch.check_baseline(case, self.tree.root)
                    self.assertEqual(summary["edges"], length)
                    self.assertEqual(summary["hits"], {p.target.id: p.bin_row.hits for p in points})

    def test_existing_stimulus_replaced_and_empty_prefix_checked(self):
        self.measure("+stim=0000", "+edges=0")
        results = self.analyze("zero")
        for key, length in (("inverse_high", 1), ("inverse_low", 2), ("pairs_low_high", 1),
                            ("pairs_high_low", 2)):
            self.replayed("zero", results, key, length, 1)

    def test_no_bins_is_an_item_not_a_zero_hit_bin(self):
        self.tree.edit_text("docs/example-u5/tb.sv", "bins high = {1};", "bins high = {1}; ignore_bins none = {0,1};")
        self.measure("+disabled")
        self.assertEqual([r["point"] for r in self.tree.read("runs/example-u5/once.json")["unmeasured"]], [0, 2])
        self.assertEqual(self.scan("empty", PLAN).code, 4)
        docs = self.assert_complete(4, "empty", PLAN)
        self.assertEqual(docs["report"]["unselected"], 0)
        results = self.analyze("available")
        for row in docs["points"]["points"]:
            if row["kind"] == "cross-bin" or row["bin"]["label"] == "gated":
                self.assertEqual((row["scan"], row["reason"]), ("UNSUPPORTED", "UNMEASURED"))
                self.assertIsNone(row["point_key"])
                self.assertIsNone(row["counters"])
                self.assertEqual(results[row["id"]]["backends"], {})
        self.replayed("available", results, "inverse_low", 2, 1)
        self.tree.edit(PLAN, lambda d: d["targets"][0]["bin"].update(label="not_gated"))
        self.assertEqual(self.scan("wrong", PLAN).code, 2)
        results, _ = self.by_id(self.documents("wrong"))
        self.assertEqual(results["gated_low"]["verdict"], "MAPPING_ERROR")

    def test_depth_three_cannot_borrow_the_baseline_hit(self):
        self.measure("+once")
        self.tree.edit(PLAN, lambda d: d["formal"].update(depth=3))
        results = self.analyze("short")
        self.replayed("short", results, "gated_low", 3, 2)
        self.assertEqual(results["gated_high"]["verdict"], "INCONCLUSIVE")

    def test_three_hits_on_a_combinational_output(self):
        self.tree.edit_text("docs/example-u5/tb.sv", "inverse: coverpoint b {",
                            "inverse: coverpoint b { option.at_least = 3;")
        for index in (2, 3):
            self.tree.edit(PLAN, lambda d: d["targets"][index]["bin"].update(at_least=3))
        self.measure("+once")
        self.replayed("three", self.analyze("three"), "inverse_low", 4, 3)

    def two_bits(self, vector):
        # 'en' enables sampling. Only 'en && advance' changes the state.
        # This makes 10 a counted hold and 01 an ignored hold.
        dut, tb = "docs/example-u5/pulse.sv", "docs/example-u5/tb.sv"
        self.tree.edit_text(dut, "if (en)", "if (en && advance)")
        self.tree.edit_text(tb, "logic [3:0]", "logic [7:0]")
        if vector:
            self.tree.edit_text(dut, "clk, en,", "clk, input logic [0:1] cmd,")
            self.tree.edit_text(dut, "logic state", "wire en = cmd[0], advance = cmd[1]; logic state")
            self.tree.edit_text(tb, "0, en, q;", "0, q; logic [0:1] cmd; wire en = cmd[0];")
            connection = "cmd"
            inputs = [{"name": "cmd", "width": 2}]
        else:
            self.tree.edit_text(dut, "clk, en,", "clk, en, advance,")
            self.tree.edit_text(tb, "0, en, q;", "0, en, advance, q;")
            connection = "{en, advance}"
            inputs = [{"name": name, "width": 1} for name in ("en", "advance")]
        self.tree.edit_text(tb, "en = stimulus[3-i];", connection + " = stimulus[7-2*i -: 2];")
        self.tree.edit(PLAN, lambda d: d["formal"].update(inputs=inputs))
        self.tree.edit(PLAN, lambda d: d["bin_search"].update(stimulus_width=8))
        self.measure("+stim=00000000")

    def test_two_inputs_can_hold_the_state_with_sampling_enabled(self):
        self.two_bits(False)
        self.tree.edit(PLAN, lambda d: d["bin_search"].update(stimulus_width=9))
        self.assert_rejected(self.run_unr("analyze", PLAN, "--out", "out/partial"), 2, "倍数", out="partial")
        self.tree.edit(PLAN, lambda d: d["bin_search"].update(stimulus_width=8))
        results = self.analyze("ports")
        self.replayed("ports", results, "gated_low", 2, 2)
        self.replayed("ports", results, "gated_high", 3, 2)
        self.assertTrue(results["gated_high"]["bin_replay"]["stimulus"].startswith("11101"))
        self.tree.edit(PLAN, lambda d: d["formal"]["inputs"].reverse())
        wrong = self.analyze("swapped-inputs", 3)
        self.assertEqual(wrong["gated_high"]["reason"], "REPLAY_MISMATCH")

    @unittest.skipUnless(os.environ.get("NATIVE_VECTORS"), "未実施: NATIVE_VECTORS が必要です")
    def test_ascending_packed_input_uses_declaration_order(self):
        self.extra_env = {"NATIVE": os.environ["NATIVE_VECTORS"]}
        self.two_bits(True)
        results = self.analyze("packed")
        self.replayed("packed", results, "gated_low", 2, 2)
        self.replayed("packed", results, "gated_high", 3, 2)
        self.assertTrue(results["gated_low"]["bin_replay"]["stimulus"].startswith("101"))

    @unittest.skipUnless(os.environ.get("NATIVE_VECTORS"), "未実施: NATIVE_VECTORS が必要です")
    def test_vector_condition_compares_every_bit(self):
        self.extra_env = {"NATIVE": os.environ["NATIVE_VECTORS"]}
        self.two_bits(True)
        self.tree.edit_text("docs/example-u5/tb.sv", "seen.sample(en,", "seen.sample(cmd == 2'b10,")
        self.measure("+stim=00000000")
        def select(d):
            d["bin_search"]["conditions"].update(gated_low={"cmd": 2, "q": 0}, gated_high={"cmd": 2, "q": 1})
        self.tree.edit(PLAN, select)
        results = self.analyze("word")
        for name, word in (("gated_low", "1010"), ("gated_high", "111010")):
            self.replayed("word", results, name, len(word) // 2, 2)
            self.assertTrue(results[name]["bin_replay"]["stimulus"].startswith(word))
        self.tree.edit(PLAN, lambda d: d["bin_search"]["conditions"]["gated_high"].update(cmd=4))
        with self.assertRaises(InputError):
            self.read()

    def test_collision_and_missing_signal_are_input_errors(self):
        self.measure("+once")
        self.tree.edit(PLAN, lambda d: d["bin_search"]["conditions"]["gated_low"].update(other=0))
        self.assert_rejected(self.run_unr("analyze", PLAN, "--out", "out/missing"), 2, "other", out="missing")
        self.tree.edit(PLAN, lambda d: d["bin_search"]["conditions"]["gated_low"].pop("other"))
        self.tree.edit_text("docs/example-u5/pulse.sv", "endmodule", "logic unr_bin_count_0; endmodule")
        self.assert_rejected(self.run_unr("analyze", PLAN, "--out", "out/collision"), 2,
                             "unr_bin_", out="collision")

    def test_bench_ignoring_edge_limit_is_detected(self):
        self.tree.edit_text("docs/example-u5/tb.sv", '"edges=%d"', '"edges_ignored=%d"')
        self.measure("+once")
        results = self.analyze("ignored", 3)
        self.assertEqual(results["gated_low"]["reason"], "REPLAY_FAILED")
        self.assertEqual(results["gated_high"]["reason"], "REPLAY_FAILED")

    def test_wrong_guard_is_exposed_by_the_original_coverage(self):
        self.measure("+once")
        self.tree.edit(PLAN, lambda d: d["bin_search"]["conditions"]["gated_low"].pop("en"))
        results = self.analyze("no-iff", 3)
        self.assertEqual(results["gated_low"]["reason"], "REACH_TIME_MISMATCH")
        self.assertEqual(results["gated_low"]["verdict"], "ERROR")

    def test_change_to_cross_condition_cannot_confirm_equal_values(self):
        self.measure("+disabled")
        def swap(d):
            conditions = d["bin_search"]["conditions"]
            conditions["inverse_low"], conditions["inverse_high"] = conditions["inverse_high"], conditions["inverse_low"]
        self.tree.edit(PLAN, swap)
        results = self.analyze("swapped", 3)
        for key in ("pairs_low_low", "pairs_high_high"):
            self.assertEqual(results[key]["reason"], "REACH_TIME_MISMATCH")
            self.assertNotIn("bin_replay", results[key])

    def test_changed_sampling_time_is_rejected(self):
        # Sample after the update, leaving the coverage source coordinates
        # and the formal DUT exactly as they were.
        self.tree.edit_text("docs/example-u5/tb.sv", "seen.sample(en, q, !q);\n      clk = 1;",
                            "clk = 1;\n      #1 seen.sample(en, q, !q);")
        self.measure("+once")
        results = self.analyze("after", 3)
        for key in ("gated_low", "gated_high"):
            self.assertEqual(results[key]["reason"], "REACH_TIME_MISMATCH")

    def test_unmapped_bins_remain_unsearched(self):
        self.measure("+once")
        self.tree.edit(PLAN, lambda d: d["bin_search"].update(conditions={"gated_low": {"q": 0, "en": 1}},
                                                            crosses={}))
        results = self.analyze("partial")
        self.replayed("partial", results, "gated_low", 3, 2)
        self.assertEqual(results["gated_high"]["reason"], "NO_FORMAL_TARGET")
        self.assertEqual(results["gated_high"]["backends"], {})

    def test_missing_replay_cannot_confirm_a_witness(self):
        self.measure("+once")
        shim = self.tree.path("sim")
        shim.write_text(f"""#!{sys.executable}
import os, sys
if any(a.startswith('--wave=') for a in sys.argv):
    sys.exit(0)
os.execv({SIM!r}, [{SIM!r}, *sys.argv[1:]])
""")
        shim.chmod(0o755)
        self.extra_env = {"KIRIMASIM": str(shim)}
        results = self.analyze("missing", 3)
        self.assertEqual(results["gated_high"]["reason"], "REPLAY_FAILED")
        self.assertFalse(any(row["verdict"] == "REACHABLE" for row in results.values()))

    def test_negative_controls_on_the_replay_files(self):
        self.measure("+once")
        prep = prepare(str(self.tree.path(PLAN)))
        misses = [p for p in prep.points if p.scan == "MISS"]
        model = binsearch.build(prep, prep.dut.data.decode(), misses)
        run = procs.run

        def edit_replay(*args):
            execution = run(*args)
            work = args[3].parent
            data = work / "coverage.json"
            result = work / "result.json"
            cov = json.loads(data.read_text())
            res = json.loads(result.read_text())
            change(cov, res)
            data.write_text(json.dumps(cov))
            if name != "hash":
                res["files"]["coverage_sha256"] = [sha256_file(data)]
            result.write_text(json.dumps(res))
            return execution

        for name, change, reason in (
            ("hash", lambda c, r: r["files"].update(coverage_sha256=["0" * 64]), "REPLAY_FAILED"),
            ("wave", lambda c, r: r["files"].update(waveforms=["other.vcd"]), "REPLAY_FAILED"),
            ("seed", lambda c, r: r.update(seed=True), "REPLAY_FAILED"),
            ("args", lambda c, r: r["args"].pop(), "REPLAY_FAILED"),
            ("warnings", lambda c, r: r["diagnostics"].update(warnings=1), "REPLAY_WARNINGS"),
            ("errors", lambda c, r: r["diagnostics"].update(errors=1), "REPLAY_FAILED"),
            ("failed", lambda c, r: r["reports"].update(assertion_failures=1), "REPLAY_FAILED"),
            ("design", lambda c, r: c.update(design="0" * 64), "REPLAY_MISMATCH"),
            ("threshold", lambda c, r: c["points"][0].update(at_least=3), "REPLAY_MISMATCH"),
            ("swapped", lambda c, r: c["points"][0].update(name="other"), "REPLAY_MISMATCH"),
            ("hits", lambda c, r: c["points"][0].update(hits=8), "REACH_TIME_MISMATCH"),
        ):
            with self.subTest(name=name), patch.object(procs, "run", side_effect=edit_replay):
                witness = replay.Witness(2, [("en", 1)], [{"en": "1"}] * 3, list(prep.plan.inputs))
                with self.assertRaises(replay.Finding) as raised:
                    binsearch.check(model, "gated_low", Path(SIM), witness, self.tree.path(name))
                self.assertEqual(raised.exception.reason, reason)

    @unittest.skipUnless(os.environ.get("REGRESS"), "未実施: REGRESS に回帰のルートを指定")
    def test_regression_accepts_the_trace_but_not_a_miss_of_a_hint(self):
        src = str(Path(os.environ["REGRESS"]) / "src")
        sys.path.insert(0, src)
        self.addCleanup(sys.path.remove, src)
        from kirimasim_regress.plan import formal_rules
        from kirimasim_regress.run import formal

        self.measure("+once")
        root = self.tree.root / "out" / "regression"
        attempt = root / "runs" / "u5" / "unseeded" / "attempt-1"
        out = attempt / "out"
        out.mkdir(parents=True)
        run = self.run_unr("analyze", PLAN, "--out", str(out / "unr"), "--regress-out", str(out))
        self.assertEqual(run.code, 4, run.stdout + run.stderr)
        doc = json.loads((out / "unr/formal.json").read_text())
        checks = {check["name"]: check for check in doc["checks"]}
        self.assertEqual(checks["pairs_low_low"]["status"], "unknown")
        self.assertEqual(checks["pairs_high_high"]["status"], "unknown")
        for key, edges in (("gated_low", 3), ("gated_high", 4)):
            trace = out / checks[key]["trace"]
            self.assertEqual(trace.parent.name, f"replay-{edges}")
            self.assertTrue(trace.is_file())
        rules = [{"check": "gated_high", "expect": ["reached"]},
                 {"check": "pairs_low_low", "expect": ["unreached"], "min_depth": 4}]
        evidence = formal.collect(attempt, root, formal_rules.source({"manifest": "unr/formal.json", "rules": rules}))
        self.assertEqual(evidence["error"], "")
        expected = {t.id: "observed" for t in self.read().targets}
        expected.update(gated_high="pass", pairs_low_low="fail")
        self.assertEqual({r["name"]: r["verdict"] for r in evidence["observations"]}, expected)
        self.assertEqual(formal.verdict(evidence)[0], "fail")
