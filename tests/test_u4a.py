"""U4a: toggle points through generated targets, searched, replayed and proven (spec section 7).

The plan docs/example-u3/plan-toggle.json selects four toggle points of the
U3 base circuit (seen10 and seen11, rise and fall) and the rise of the input
en, measured with --code-coverage=toggle (definitions code-2). The table
docs/example-u3/targets-toggle.json gives, for each direction of each
register, a condition sampled at an edge that holds when that edge changes
the bit that way. A toggle monitor (shadow registers on the copy the test
ran) ties each target to the bit's actual change between two edges.

The fakes know the base circuit: kirimasim counts the registers' toggles
on the FSM's samples, the checkers reach seen10's rise at sample 2, the
shell proves seen10's fall and seen11's two directions unreachable. With
FORK, KIRIMASIM and PROOF_TOOLS set, Real runs the real tools (acceptance
tests C02, C07 and C13 for toggles).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from typing import Any

from support import REPO, ScanCase, sha256_file
from test_u2b import ProofCase
from test_u3b import EXAMPLE, U3bCase

from kirimasim_unr import replay, targets
from kirimasim_unr.errors import InputError

PLAN = "docs/example-u3/plan-toggle.json"
FIXTURES = REPO / "tests" / "fixtures" / "u4a"
C02 = FIXTURES / "c02"
OFFSETS = FIXTURES / "offsets"
REACHED = ("REACHABLE", "WITNESS_REPLAYED")
CHECKED = ("UNREACHABLE", "CERTIFICATE_CHECKED")
NO_TARGET = ("UNSUPPORTED", "NO_FORMAL_TARGET")
NOT_ANCHORED = ("INCONCLUSIVE", "MAPPING_NOT_PROVEN")
EXPECTED = {"seen10_rise": REACHED, "seen10_fall": CHECKED, "seen11_rise": CHECKED, "seen11_fall": CHECKED,
            "en_rise": NO_TARGET}


class U4aCase(U3bCase, ProofCase):
    def setUp(self) -> None:
        super().setUp()
        example = self.tree.root / "docs" / "example-u3"
        for name in ("plan-toggle.json", "targets-toggle.json"):
            shutil.copyfile(EXAMPLE / name, example / name)
        runs = self.tree.root / "runs" / "example-u3"
        for mode in ("idle", "drive"):
            for name in (f"{mode}-toggle.json", f"{mode}-toggle-result.json"):
                shutil.copyfile(FIXTURES / name, runs / name)
        self.tree.edit(PLAN, lambda doc: (doc["formal"].update(backends=list(self.backends)),
                                          doc["proof"].update(timeout_s=5)))

    def run_analyze(self, *extra: str, out: str = "analyze") -> Any:
        return self.analyze(*extra, out=out, plan=PLAN)

    def edit_table(self, change: Any) -> None:
        path = self.tree.root / "docs" / "example-u3" / "targets-toggle.json"
        document = json.loads(path.read_text(encoding="utf-8"))
        change(document)
        path.write_text(json.dumps(document, indent=2), encoding="utf-8")

    def edit_target(self, target_id: str, **fields: Any) -> None:
        def change(document: dict) -> None:
            for target in document["targets"]:
                if target["id"] == target_id:
                    target.update(fields)
        self.edit_table(change)

    def candidates(self, docs: dict[str, Any]) -> dict[str, dict[str, Any]]:
        return {c["id"]: c for c in docs["review"]["candidates"]}


class Table(unittest.TestCase):
    def test_retry_marker_requires_a_later_sample_and_the_exact_trace(self):
        marker = targets.AFTER_FIRST
        for values in ("0", "10", "00", "010", "011"):
            witness = replay.Witness(len(values) - 1, [(marker, 1), ("q", 1)],
                                     [{marker: v, "q": "0"} for v in values], [])
            if values == "011":
                clean = replay.without_marker(witness, marker)
                self.assertEqual(clean.signals, [("q", 1)])
                self.assertEqual(clean.rows, [{"q": "0"}] * 3)
                self.assertIn(marker, witness.rows[0])
            else:
                with self.assertRaises(replay.Finding) as caught:
                    replay.without_marker(witness, marker)
                self.assertEqual(caught.exception.reason, "WITNESS_INVALID")

    def load_changed(self, change: Any, root: Path) -> None:
        document = json.loads((EXAMPLE / "targets-toggle.json").read_text(encoding="utf-8"))
        change(document)
        path = root / "changed.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        targets.load(path, "changed.json")

    def test_refused(self) -> None:
        import tempfile
        cases = {
            "code-1": (lambda d: d.update(definitions="code-1"), "code-2"),
            "arm": (lambda d: d["targets"][0].update(arm="true"), "rise@"),
            "no signal": (lambda d: d["targets"][0].pop("signal"), "signal"),
            # The bit is the arm's offset; an index would name another bit in [0:7] (review of U4a, finding 1).
            "index": (lambda d: d["targets"][0].update(signal="hi[0]"), "添字なし"),
            "parent": (lambda d: d["targets"][0].update(parent="x"), "line の目標だけ"),
        }
        with tempfile.TemporaryDirectory() as root:
            for name, (change, needle) in cases.items():
                with self.subTest(name):
                    with self.assertRaises(InputError) as caught:
                        self.load_changed(change, Path(root))
                    self.assertIn(needle, caught.exception.message)

    def test_bit_by_offset(self) -> None:
        # The simulator counts a bit's offset from the least significant bit of the packed value: in
        # logic [0:1] q, rise@0 is q[1]; in a byte or a packed struct there is no range to read.
        target = targets.Target("q_fall3", "toggle", "", 2, 9, 7, "fall@3", "1'b0", "", "q")
        self.assertEqual((target.name, target.bit), ("q", "(((q) >> 3) & 1'b1)"))

    def test_monitor(self) -> None:
        # The shadow registers watch only; the monitor compares the target one edge earlier with the change.
        hi_rise = targets.Target("hi_rise", "toggle", "", 2, 9, 0, "rise@0", "!hi && en && lo", "", "hi")
        self.assertEqual(targets.toggle_monitor(hi_rise, "clk"), (
            "logic unr_v_hi_rise = 1'b0, unr_p_hi_rise = 1'b0, unr_s_hi_rise = 1'b0; "
            "always_ff @(posedge clk) begin unr_v_hi_rise <= 1'b1; unr_p_hi_rise <= ((((hi) >> 0) & 1'b1)); "
            "unr_s_hi_rise <= ((!hi && en && lo) != 1'b0); end "
            "unr_x_hi_rise: cover property (@(posedge clk) (unr_v_hi_rise && (unr_s_hi_rise != "
            "(!unr_p_hi_rise && ((((hi) >> 0) & 1'b1))))));"))
        fall = targets.Target("q_fall", "toggle", "", 2, 9, 7, "fall@3", "1'b0", "", "q")
        self.assertIn("(unr_p_q_fall && !((((q) >> 3) & 1'b1)))", targets.toggle_monitor(fall, "clk"))

    def test_registers(self) -> None:
        # Only a register of the clock, written by nonblocking assignments, changes at the edges alone.
        dut = (EXAMPLE / "fsm_seen.sv").read_text(encoding="utf-8")

        def problem(signal: str, line: int, column: int, text: str = dut) -> str | None:
            target = targets.Target("t", "toggle", "", line, column, 0, "rise@0", "1'b1", "", signal)
            return targets.register_problem(target, text, "fsm_seen", "clk")

        def added(statement: str) -> str | None:
            return problem("hi", 2, 9, dut.replace("endmodule", statement + "\nendmodule"))

        for signal, line in (("hi", 2), ("lo", 3), ("seen10", 4), ("seen11", 5)):
            self.assertIsNone(problem(signal, line, 9), signal)
        self.assertIn("ポート", problem("en", 1, 34))
        self.assertIn("宣言がありません", problem("hi", 3, 9))
        changed = {
            "assign hi = en;": "assign",
            "initial hi = 1'b0;": "ブロッキング",
            "always @(posedge clk) {hi, lo} = 2'b0;": "ブロッキング",
            "always_comb hi <= en;": "always_comb",
            "initial hi++;": "++",
            "initial force hi = 1'b1;": "force",
            # Review of U4a, finding 4: writes the old pattern did not see.
            "always_comb hi.a = en;": "ブロッキング",
            "always_comb hi[i[0]] = en;": "ブロッキング",
            "always_comb {lo, {hi}} = en;": "ブロッキング",
            "always_comb {>>{hi}} = en;": "ブロッキング",
            "initial set(hi);": "呼び出し",
            "always_ff @(posedge clk) hi <= f(hi);": "呼び出し",
            "initial $display(\"endmodule\"); always_comb hi <= en;": "always_comb",
            "initial $display(\"a//b\"); always_comb hi <= en;": "always_comb",
            "function automatic void f(); hi = 1'b1; endfunction": "function",
            "if (1) begin : g always_comb hi <= en; end": "generate",
            "generate always_comb hi <= en; endgenerate": "generate",
            "sub u(.*);": ".*",
            "sub u(.hi);": "宣言かインスタンス",
            "sub u(.x(hi));": "宣言かインスタンス",
            "always @(posedge clk or posedge en) hi <= 1'b0;": "posedge en",
            "always_ff @(posedge clk iff en) hi <= 1'b0;": "iff",
            "always @(en) fsm_seen.hi = en;": "ブロッキング",
            "initial $root.tb.dut.hi = 1'b0;": "ブロッキング",
        }
        for statement, needle in changed.items():
            self.assertIn(needle, added(statement) or "", statement)
        self.assertIn("ブロッキング", problem("hi", 2, 9, dut.replace("hi <= ", "hi = ", 1)))
        self.assertIn("遅延", problem("hi", 2, 9, dut.replace("hi <= ", "hi <= #1 ", 1)))
        self.assertIn("always_ff", problem("hi", 2, 9, dut.replace("posedge clk", "negedge clk")))
        self.assertIn("書き換える文がありません", problem("hi", 2, 9, dut.replace("hi <= !hi && lo;", "")))
        # Other processes, reads, comparisons, members of other names and comments leave hi a register.
        for statement in ("assign w = en;", "always_comb w = hi;", "assign w = (hi <= lo);", "assign w = {hi, lo};",
                          "// assign hi = en;", "/* always_comb hi = en; */", "always_ff @(posedge clk) if (hi <= lo) lo <= 1'b0;",
                          "always_comb case (hi) 1'b0: w = 1; default: w = 0; endcase", "assign w = s.hi;",
                          "sub u(.hi(w));", "always_comb w = $past(hi);", "initial $display(\"%b\", hi);",
                          "c_hi: cover property (@(posedge clk) hi && !lo);", "assign w = x[hi];"):
            self.assertIsNone(added(statement), statement)

    def test_written_from_another_module(self) -> None:
        # An upward name of the top reaches its register from any module of the file.
        dut = (EXAMPLE / "fsm_seen.sv").read_text(encoding="utf-8")
        target = targets.Target("t", "toggle", "", 2, 9, 0, "rise@0", "1'b1", "", "hi")
        for statement, refused in (("always @(en) fsm_seen.hi = en;", True), ("assign hi = en;", False),
                                   ("always @(en) other.hi = en;", False)):
            with self.subTest(statement):
                text = dut + f"\nmodule helper(input logic en);\n  {statement}\nendmodule\n"
                problem = targets.register_problem(target, text, "fsm_seen", "clk")
                self.assertEqual(problem is not None and "別のモジュール" in problem, refused, problem)

    def test_scope(self) -> None:
        # Review of U4a, finding 3: the monitors read the module's names. A declaration in a generate block
        # or a procedural block is another signal of the same name.
        dut = (EXAMPLE / "fsm_seen.sv").read_text(encoding="utf-8")
        text = dut.replace("endmodule", "if (1) begin : g\n  logic hi;\n  always_ff @(posedge clk) hi <= en;\nend\n"
                                        "endmodule")
        inner = targets.Target("t", "toggle", "", 16, 9, 0, "rise@0", "1'b1", "", "hi")
        self.assertIn("直下にありません", targets.register_problem(inner, text, "fsm_seen", "clk"))
        outer = targets.Target("t", "toggle", "", 2, 9, 0, "rise@0", "1'b1", "", "hi")
        self.assertIn("generate", targets.register_problem(outer, text, "fsm_seen", "clk"))

    def test_declarations(self) -> None:
        # The table names each toggle's declaration (exit 2 otherwise).
        dut = (C02 / "toggles.sv").read_text(encoding="utf-8")
        table = targets.load(C02 / "targets.json", "targets.json")
        sha = sha256_file(C02 / "toggles.sv")
        targets.check_table(table, "toggles", "clk", sha, dut)
        document = json.loads((C02 / "targets.json").read_text(encoding="utf-8"))
        next(r for r in document["targets"] if r["id"] == "r_rise")["signal"] = "q"
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "t.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaises(InputError) as caught:
                targets.check_table(targets.load(path, "t.json"), "toggles", "clk", sha, dut)
            self.assertIn("宣言がありません", caught.exception.message)


class Toggles(U4aCase):
    def test_c13(self) -> None:
        # C13 for toggles: seen10's rise reached and replayed at the original point, the other three
        # proven unreachable and anchored, en's rise without a target.
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 4)
        self.assertEqual(self.verdicts(docs), EXPECTED)
        results = self.results(docs)
        out = self.out()
        record = results["seen10_rise"]["backends"]["informal"]
        self.assertEqual((record["sample"], record["witness"]), (2, "REPLAYED"))
        check = json.loads((out / record["check"] / "check.json").read_text(encoding="utf-8"))
        self.assertEqual(check["reach_time"], {"code_counts": [{"edges": 2, "count": 0},
                                                               {"edges": 3, "count": 1}]})
        candidates = self.candidates(docs)
        self.assertEqual(list(candidates), ["seen10_fall", "seen11_rise", "seen11_fall"])
        for point, (line, ordinal, arm) in {"seen10_fall": (4, 1, "fall@0"), "seen11_rise": (5, 0, "rise@0"),
                                            "seen11_fall": (5, 1, "fall@0")}.items():
            candidate = candidates[point]
            draft = candidate["exclude_draft"]
            self.assertEqual((draft["kind"], draft["source"], draft["ordinal"], draft["arm"]),
                             ("toggle", [0, line, 9], ordinal, arm))
            structure = candidate["structure"]
            self.assertEqual((structure["chain"], structure["root"], structure["anchored"]), ([], None, True))
            self.assertEqual(structure["monitors"], {f"unr_x_{point}": "PROVEN"})
            self.assertIn("トグル", candidate["checked_scope"])
            paths = [e["path"] for e in candidate["evidence"]]
            self.assertIn("evidence/targets/monitors/dut.sv", paths)
            for item in candidate["evidence"]:
                self.assertEqual(item["sha256"], sha256_file(out / item["path"]), item["path"])
        # Two shell runs: the searched copy (no shadow registers) and the copy the test ran.
        launches = self.launches(self.shell_log)
        self.assertEqual(len(launches), 2)
        proof = docs["report"]["analysis"]["proof"]
        searched = (out / proof["run"]["evidence"] / "dut.sv").read_text(encoding="utf-8")
        whole = (out / proof["toggles"]["evidence"] / "dut.sv").read_text(encoding="utf-8")
        self.assertEqual(searched, (out / "evidence" / "targets" / "dut.sv").read_text(encoding="utf-8"))
        self.assertEqual(whole, (out / "evidence" / "targets" / "monitors" / "dut.sv").read_text(encoding="utf-8"))
        self.assertNotIn("unr_p_", searched)
        self.assertIn("unr_x_seen10_fall: cover property", whole)
        self.assertEqual(set(proof["structure"].values()), {"PROVEN"})
        self.assertEqual(len(proof["structure"]), 8)
        # The table's counts on both runs, the toggle monitors never holding in the test.
        check = docs["report"]["analysis"]["targets"]["check"]
        self.assertEqual((check["counts"]["status"], check["more_runs"][0]["counts"]["status"]),
                         ("CONSISTENT", "CONSISTENT"))

    def test_search_alone(self) -> None:
        # Without the proof: the reachable rise replayed, the rest undecided (C13, bounded search only).
        self.tree.edit(PLAN, lambda doc: doc.pop("proof"))
        docs = self.assert_analyzed(self.run_analyze(), 4)
        verdicts = self.verdicts(docs)
        self.assertEqual(verdicts["seen10_rise"], REACHED)
        for point in ("seen10_fall", "seen11_rise", "seen11_fall"):
            self.assertEqual(verdicts[point][0], "INCONCLUSIVE", point)
        self.assertEqual(verdicts["en_rise"], NO_TARGET)
        self.assertEqual(docs["review"]["candidates"], [])

    def test_wrong_condition_fails_the_counts(self) -> None:
        # A target that misses the drive run's rise of hi: the counts on that run fail the generator, so
        # no toggle target is used (C07, spec section 7: one point fails the kind).
        self.edit_target("hi_rise", condition="1'b0")
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 2)
        check = docs["report"]["analysis"]["targets"]["check"]
        self.assertEqual((check["counts"]["status"], check["more_runs"][0]["counts"]["status"]),
                         ("CONSISTENT", "MISMATCH"))
        verdicts = self.verdicts(docs)
        for point in ("seen10_rise", "seen10_fall", "seen11_rise", "seen11_fall"):
            self.assertEqual(verdicts[point], ("MAPPING_ERROR", "TARGET_COUNT_MISMATCH"), point)
        self.assertEqual(self.launches(self.shell_log), [])

    def test_target_for_the_wrong_edge(self) -> None:
        # seen10's rise written one edge late: the counts match nowhere, the target fails (C07).
        self.edit_target("seen10_rise", condition="seen10 && hi && !lo")
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 2)
        self.assertEqual(self.verdicts(docs)["seen10_rise"][0], "MAPPING_ERROR")

    def test_shell_reaches_a_toggle_monitor(self) -> None:
        # The shell finds a state where the target and the bit's change differ: the target is unusable.
        self.shell_scenario(statuses={"unr_x_seen11_rise": "covered"})
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 2)
        verdicts = self.verdicts(docs)
        self.assertEqual(verdicts["seen11_rise"], ("MAPPING_ERROR", "DECISION_VIOLATED"))
        self.assertIn("トグルの目標", self.results(docs)["seen11_rise"]["message"])
        self.assertEqual(verdicts["seen11_fall"], CHECKED)

    def test_toggle_monitor_not_proven(self) -> None:
        self.shell_scenario(statuses={"unr_x_seen11_fall": "unknown"})
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 4)
        self.assertEqual(self.verdicts(docs)["seen11_fall"], NOT_ANCHORED)
        self.assertIn("unr_x_seen11_fall", self.results(docs)["seen11_fall"]["message"])

    def test_one_run(self) -> None:
        self.tree.edit(PLAN, lambda doc: doc.pop("code_target_runs"))
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 4)
        for point in ("seen10_fall", "seen11_rise", "seen11_fall"):
            self.assertEqual(self.verdicts(docs)[point], NOT_ANCHORED, point)

    def test_not_a_register(self) -> None:
        # A target for the input en: its toggles happen between the edges, so the point is unsupported.
        self.edit_table(lambda doc: doc["targets"].append(
            {"id": "en_rise", "kind": "toggle", "signal": "en", "instance": "", "line": 1, "column": 34,
             "ordinal": 0, "arm": "rise@0", "condition": "1'b0"}))
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 4)
        self.assertEqual(self.verdicts(docs), dict(EXPECTED, en_rise=("UNSUPPORTED", "TOGGLE_NOT_EDGE_SAMPLED")))
        self.assertIn("ポート", self.results(docs)["en_rise"]["message"])

    def test_hit_toggle_proven_unreachable(self) -> None:
        # The drive run hits seen10's rise; a wrong proof calls its target unreachable.
        self.fork_scenario(covered={"unr_t_seen10_rise": None})
        self.shell_scenario(statuses={"unr_t_seen10_rise": "unreachable"})
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 3)
        self.assertEqual(self.verdicts(docs)["seen10_rise"], ("DISAGREEMENT", "PROOF_AGAINST_SIMULATION"))
        self.assertEqual(docs["review"]["candidates"], [])


@unittest.skipUnless(all(os.access(os.environ.get(k, ""), os.X_OK) for k in ("KIRIMASIM", "NATIVE", "FORK")),
                     "KIRIMASIM、NATIVE、FORK を指定")
class AfterReset(ScanCase):
    fixtures = False

    def test_fall_after_first_reset(self):
        root = self.tree.root
        (root / "dut.sv").write_text("""module dut(input logic clk, rst_n, en);
  logic q;
  always_ff @(posedge clk) if (!rst_n) q <= 0; else if (en) q <= 1;
  logic started = 0;
  always_ff @(posedge clk) started <= 1;
  am: assume property (@(posedge clk) !started |-> !rst_n);
endmodule
""")
        (root / "tb.sv").write_text("""module tb;
  logic clk = 0, rst_n = 0, en = 0;
  dut dut (.*);
  always #5 clk = !clk;
  initial begin repeat (2) @(negedge clk); rst_n = 1; @(negedge clk); $finish; end
endmodule
""")
        run = subprocess.run([os.environ["KIRIMASIM"], "--top=tb", "--coverage=cov.json",
                              "--result=result.json", "--code-coverage=toggle", "--coverage-scope=tb.dut",
                              "dut.sv", "tb.sv"], cwd=root, capture_output=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr)
        common = dict(id="fall", kind="toggle", ordinal=1, arm="fall@0")
        self.tree.write("targets.json", dict(
            schema="kirimasim-unr.targets/1", generator=dict(name="hand-written", version="1"),
            definitions="code-2", top="dut", clock="clk", source_sha256=sha256_file(root / "dut.sv"),
            targets=[dict(common, signal="q", instance="", line=2, column=9, condition="q && !rst_n")]))
        for depth, role, code in ((3, "reset", 0), (2, "reset", 4), (3, "environment", 4)):
            name = f"depth{depth}-{role}"
            self.tree.write("plan.json", dict(
                schema="kirimasim-unr.plan/1", code_targets="targets.json",
                simulation=dict(result="result.json", coverage="cov.json", top="tb",
                                instance="tb.dut", sources=["dut.sv", "tb.sv"]),
                formal=dict(top="dut", source="dut.sv", clock="clk", edge="posedge", initial="declared_or_free",
                            inputs=[dict(name=n, width=1) for n in ("rst_n", "en")], assumptions=["am"],
                            depth=depth, backends=["informal", "native"], timeout_s=30, assumption_roles=dict(am=role)),
                targets=[dict(common, name="tb.dut", source=[1, 2, 9])]))
            run = self.run_unr("analyze", "plan.json", "--out", f"out/{name}", "--rerun-baseline")
            self.assertEqual(run.code, code, run.stdout + run.stderr)
            point = self.documents(name)["report"]["results"][0]
            self.assertNotIn(targets.AFTER_FIRST, (self.out(name) / "evidence/targets/dut.sv").read_text())
            for backend in ("informal", "native"):
                record = point["backends"][backend]
                if code == 4:
                    self.assertEqual(point["reason"], "WITNESS_NEEDS_INITIAL_STATE")
                    self.assertEqual("after_first" in record, depth == 2)
                    continue
                self.assertEqual((record["sample"], record["witness"]), (2, "REPLAYED"))
                self.assertEqual(record["first_attempt"]["witness"], "WITNESS_NEEDS_INITIAL_STATE")
                check = json.loads((self.out(name) / record["check"] / "check.json").read_bytes())
                self.assertEqual(check["checked_marker"], targets.AFTER_FIRST)
                self.assertEqual([c["count"] for c in check["reach_time"]["code_counts"]], [0, 1])
                self.assertEqual([s["values"]["q"] for s in check["states"]], ["x", "0", "1"])


@unittest.skipUnless(os.environ.get("FORK") and os.environ.get("KIRIMASIM") and os.environ.get("PROOF_TOOLS"),
                     "FORK、KIRIMASIM、PROOF_TOOLS を指定したときだけ実ツールで確かめます")
class Real(U4aCase):
    """C02, C07 and C13 for toggles with the real fork, upstream shell, checkers and kirimasim."""

    def setUp(self) -> None:
        super().setUp()
        for name in ("FORK", "NATIVE", "KIRIMASIM", "PROOF_TOOLS"):
            if os.environ.get(name):
                self.extra_env[name] = os.environ[name]
            else:
                self.extra_env.pop(name, None)
        backends = ["informal", "native"] if os.environ.get("NATIVE") else ["informal"]
        self.tree.edit(PLAN, lambda doc: (doc["formal"].update(backends=backends),
                                          doc["proof"].update(timeout_s=60)))

    def generate_toggles(self) -> list[dict]:
        if not os.environ.get("UNR_TARGETS"):
            self.skipTest("UNR_TARGETS に生成器を指定")
        from test_target_producer import extended_producer
        if not extended_producer():
            self.skipTest("unr-targets 0.2 以降")
        root = self.tree.root / "docs/example-u3"
        generated = subprocess.run([os.environ["UNR_TARGETS"], "--toggle", "fsm_seen", "clk", "fsm_seen.sv"],
                                   cwd=root, capture_output=True, timeout=30)
        self.assertEqual(generated.returncode, 0, generated.stderr)
        (root / "targets-toggle.json").write_bytes(generated.stdout)
        rows = json.loads(generated.stdout)["targets"]
        self.assertEqual([(t["signal"], t["arm"]) for t in rows],
                         [(reg, arm) for reg in ("hi", "lo", "seen10", "seen11") for arm in ("rise@0", "fall@0")])
        return rows

    def test_generated_c13(self) -> None:
        self.generate_toggles()
        self.check_c13()

    def test_generated_c07(self) -> None:
        # A faulty generator can pass idle and still miss the second run's rise of hi.
        rows = self.generate_toggles()
        rise, = [t for t in rows if t["signal"] == "hi" and t["arm"] == "rise@0"]
        self.edit_target(rise["id"], condition="1'b0")
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 2)
        check = docs["report"]["analysis"]["targets"]["check"]
        self.assertEqual((check["counts"]["status"], check["more_runs"][0]["counts"]["status"]),
                         ("CONSISTENT", "MISMATCH"))
        for point in ("seen10_rise", "seen10_fall", "seen11_rise", "seen11_fall"):
            self.assertEqual(self.verdicts(docs)[point], ("MAPPING_ERROR", "TARGET_COUNT_MISMATCH"), point)
        self.assertEqual(docs["review"]["candidates"], [])

    def test_c13(self) -> None:
        self.check_c13()

    def check_c13(self) -> None:
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 4)
        self.assertEqual(self.verdicts(docs), EXPECTED)
        self.assertEqual(list(self.candidates(docs)), ["seen10_fall", "seen11_rise", "seen11_fall"])
        proof = docs["report"]["analysis"]["proof"]
        self.assertEqual(set(proof["structure"].values()), {"PROVEN"})
        for candidate in self.candidates(docs).values():
            self.assertTrue(candidate["structure"]["anchored"])
            self.assertEqual(candidate["simulation_check"]["state"], "CONSISTENT")

    def test_c13_search_alone(self) -> None:
        self.tree.edit(PLAN, lambda doc: doc.pop("proof"))
        docs = self.assert_analyzed(self.run_analyze(), 4)
        verdicts = self.verdicts(docs)
        self.assertEqual(verdicts["seen10_rise"], REACHED)
        for point in ("seen10_fall", "seen11_rise", "seen11_fall"):
            self.assertEqual(verdicts[point][0], "INCONCLUSIVE", point)

    def test_c07_wrong_edge(self) -> None:
        self.edit_target("seen10_rise", condition="seen10 && hi && !lo")
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 2)
        self.assertEqual(self.verdicts(docs)["seen10_rise"][0], "MAPPING_ERROR")

    def test_c02(self) -> None:
        # C02 for toggles on tests/fixtures/u4a/c02: a pulse that returns within one time slot, two bits
        # changing in opposite directions at one edge, and a change from X. The table's counts match the
        # simulator's measurement on both runs; the pulse and the net are unsupported.
        work = self.tree.root / "c02"
        shutil.copytree(C02, work)
        (work / "runs").mkdir()
        for mode in ("idle", "drive"):
            completed = subprocess.run(
                [os.environ["KIRIMASIM"], "--state=4", "--top=tb", "--code-coverage=toggle",
                 f"--coverage=runs/{mode}.json", f"--result=runs/{mode}-result.json", "toggles.sv", "tb.sv",
                 f"+{mode}"], cwd=work, capture_output=True, text=True, timeout=120)
            self.assertEqual(completed.returncode, 0, completed.stderr)
        drive = json.loads((work / "runs" / "drive.json").read_text(encoding="utf-8"))
        counts = {(p["source"][1], p["arm"]): p["count"] for p in drive["code"]["points"]
                  if p["instance"] == "tb.dut"}
        # The simulator: the pulse never counts, the bits of q both ways twice, r's change from X never.
        self.assertEqual([counts[(4, a)] for a in ("rise@0", "fall@0")], [0, 0])
        self.assertEqual([counts[(2, a)] for a in ("rise@0", "fall@0", "rise@1", "fall@1")], [2, 2, 2, 2])
        self.assertEqual([counts[(3, a)] for a in ("rise@0", "fall@0")], [0, 0])
        run = self.analyze("--rerun-baseline", out="c02-out", plan="c02/plan.json")
        docs = self.assert_proved(run, 4, "c02-out")
        check = docs["report"]["analysis"]["targets"]["check"]
        self.assertEqual((check["counts"]["status"], check["more_runs"][0]["counts"]["status"]),
                         ("CONSISTENT", "CONSISTENT"))
        verdicts = self.verdicts(docs)
        self.assertEqual(verdicts["q_rise0"], REACHED)
        self.assertEqual(verdicts["q_fall1"], REACHED)
        # The checker sets r to 0 at sample 0; the simulator starts it at X and counts no rise from X.
        self.assertEqual(verdicts["r_rise"], ("INCONCLUSIVE", "WITNESS_NEEDS_INITIAL_STATE"))
        for point in ("pulse_rise", "w_rise"):
            self.assertEqual(verdicts[point], ("UNSUPPORTED", "TOGGLE_NOT_EDGE_SAMPLED"), point)
        self.assertEqual(docs["review"]["candidates"], [])

    def simulate(self, source: Path, name: str, dut: str, change: Any = None) -> Path:
        """A fixture directory in the tree, its DUT changed by ``change`` (table hash kept in step), run idle
        and drive."""
        work = self.tree.root / name
        shutil.copytree(source, work)
        if change is not None:
            change(work)
            document = json.loads((work / "targets.json").read_text(encoding="utf-8"))
            document["source_sha256"] = sha256_file(work / dut)
            (work / "targets.json").write_text(json.dumps(document, indent=2), encoding="utf-8")
        (work / "runs").mkdir()
        for mode in ("idle", "drive"):
            completed = subprocess.run(
                [os.environ["KIRIMASIM"], "--state=4", "--top=tb", "--code-coverage=toggle",
                 f"--coverage=runs/{mode}.json", f"--result=runs/{mode}-result.json", dut, "tb.sv", f"+{mode}"],
                cwd=work, capture_output=True, text=True, timeout=120)
            self.assertEqual(completed.returncode, 0, completed.stderr)
        return work

    @unittest.skipUnless(os.environ.get("UNR_TARGETS"), "UNR_TARGETS に生成器を指定")
    def test_generated_c02(self) -> None:
        # Keep the bit changes and initial X from C02. The blocking pulse is outside D6.
        from test_target_producer import extended_producer
        if not extended_producer():
            self.skipTest("unr-targets 0.2 以降")

        def registers(work: Path) -> None:
            path = work / "toggles.sv"
            original = subprocess.run([os.environ["UNR_TARGETS"], "--toggle", "toggles", "clk", path.name],
                                      cwd=work, capture_output=True, timeout=30)
            self.assertEqual((original.returncode, original.stdout), (2, b""), original.stderr)
            text = path.read_text()
            before, rest = text.split("  always @(posedge clk) begin")
            path.write_text(before + rest.split("  end\n", 1)[1])
            run = subprocess.run([os.environ["UNR_TARGETS"], "--toggle", "toggles", "clk", path.name],
                                 cwd=work, capture_output=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
            (work / "targets.json").write_bytes(run.stdout)
            self.assertEqual({t["signal"] for t in json.loads(run.stdout)["targets"]}, {"q", "r"})

        self.simulate(C02, "c02", "toggles.sv", registers)
        docs = self.assert_proved(self.analyze("--rerun-baseline", out="c02-gen", plan="c02/plan.json"), 4,
                                  "c02-gen")
        self.assertEqual(self.verdicts(docs), {"q_rise0": REACHED, "q_fall1": REACHED,
                                              "r_rise": ("INCONCLUSIVE", "WITNESS_NEEDS_INITIAL_STATE"),
                                              "w_rise": NO_TARGET, "pulse_rise": NO_TARGET})
        self.assertEqual(docs["review"]["candidates"], [])

    def test_offsets(self) -> None:
        # Review of U4a, finding 1 and 2: the bit is its offset from the least significant bit. In logic [4:3] c
        # rise@0 is c[3]; a byte has no range in its declaration. The monitors read (signal >> N) & 1.
        self.simulate(OFFSETS, "offsets", "offsets.sv")
        docs = self.assert_proved(self.analyze("--rerun-baseline", out="offsets-out", plan="offsets/plan.json"), 0,
                                  "offsets-out")
        verdicts = self.verdicts(docs)
        for point in ("c_rise0", "b_fall0", "b_rise1"):
            self.assertEqual(verdicts[point], REACHED, point)
        for point in ("c_fall0", "c_rise1"):
            self.assertEqual(verdicts[point], CHECKED, point)
        self.assertEqual(list(self.candidates(docs)), ["c_fall0", "c_rise1"])
        self.assertEqual(set(docs["report"]["analysis"]["proof"]["structure"].values()), {"PROVEN"})

    def test_offset_against_an_index(self) -> None:
        # The same table on logic [0:1] c: rise@0 is now c[1], which c <= 2'b01 raises. A condition written for
        # c[0] (never) is caught; nothing of c is proven unreachable from it.
        def ascending(work: Path) -> None:
            dut = work / "offsets.sv"
            dut.write_text(dut.read_text(encoding="utf-8").replace("[4:3]", "[0:1]"), encoding="utf-8")
            document = json.loads((work / "targets.json").read_text(encoding="utf-8"))
            next(r for r in document["targets"] if r["id"] == "c_rise0")["condition"] = "1'b0"
            (work / "targets.json").write_text(json.dumps(document, indent=2), encoding="utf-8")

        self.simulate(OFFSETS, "offsets", "offsets.sv", ascending)
        run = self.analyze("--rerun-baseline", out="offsets-out", plan="offsets/plan.json")
        docs = self.assert_analyzed(run, 2, "offsets-out")
        self.assertEqual(self.verdicts(docs)["c_rise0"][0], "MAPPING_ERROR")
        self.assertEqual(docs["review"]["candidates"], [])


if __name__ == "__main__":
    unittest.main()
