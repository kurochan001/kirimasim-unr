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

from support import REPO, sha256_file
from test_u2b import ProofCase
from test_u3b import EXAMPLE, U3bCase

from kirimasim_unr import targets
from kirimasim_unr.errors import InputError

PLAN = "docs/example-u3/plan-toggle.json"
FIXTURES = REPO / "tests" / "fixtures" / "u4a"
C02 = FIXTURES / "c02"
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
            "another bit": (lambda d: d["targets"][0].update(signal="hi[1]"), "ビット 0"),
            "bit of a later arm": (lambda d: d["targets"][0].update(arm="rise@2", signal="hi"), "ビット 2"),
            "parent": (lambda d: d["targets"][0].update(parent="x"), "line の目標だけ"),
        }
        with tempfile.TemporaryDirectory() as root:
            for name, (change, needle) in cases.items():
                with self.subTest(name):
                    with self.assertRaises(InputError) as caught:
                        self.load_changed(change, Path(root))
                    self.assertIn(needle, caught.exception.message)

    def test_signal_with_a_bit(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "t.json"
            document = json.loads((EXAMPLE / "targets-toggle.json").read_text(encoding="utf-8"))
            document["targets"][0].update(arm="fall@3", signal="hi[3]")
            path.write_text(json.dumps(document), encoding="utf-8")
            table = targets.load(path, "t.json")
            self.assertEqual((table.targets[0].signal, table.targets[0].name), ("hi[3]", "hi"))

    def test_monitor(self) -> None:
        # The shadow registers watch only; the monitor compares the target one edge earlier with the change.
        hi_rise = targets.Target("hi_rise", "toggle", "", 2, 9, 0, "rise@0", "!hi && en && lo", "", "hi")
        self.assertEqual(targets.toggle_monitor(hi_rise, "clk"), (
            "logic unr_v_hi_rise = 1'b0, unr_p_hi_rise = 1'b0, unr_s_hi_rise = 1'b0; "
            "always_ff @(posedge clk) begin unr_v_hi_rise <= 1'b1; unr_p_hi_rise <= (hi); "
            "unr_s_hi_rise <= ((!hi && en && lo) != 1'b0); end "
            "unr_x_hi_rise: cover property (@(posedge clk) (unr_v_hi_rise && (unr_s_hi_rise != "
            "(!unr_p_hi_rise && (hi)))));"))
        fall = targets.Target("q_fall", "toggle", "", 2, 9, 1, "fall@3", "1'b0", "", "q[3]")
        self.assertIn("(unr_p_q_fall && !(q[3]))", targets.toggle_monitor(fall, "clk"))

    def test_registers(self) -> None:
        # Only a register of the clock, written by nonblocking assignments, changes at the edges alone.
        dut = (EXAMPLE / "fsm_seen.sv").read_text(encoding="utf-8")

        def problem(signal: str, line: int, column: int, text: str = dut) -> str | None:
            target = targets.Target("t", "toggle", "", line, column, 0, "rise@0", "1'b1", "", signal)
            return targets.register_problem(target, text, "fsm_seen", "clk")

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
        }
        for statement, needle in changed.items():
            self.assertIn(needle, problem("hi", 2, 9, dut.replace("endmodule", statement + "\nendmodule")), statement)
        self.assertIn("ブロッキング", problem("hi", 2, 9, dut.replace("hi <= ", "hi = ", 1)))
        self.assertIn("always_ff", problem("hi", 2, 9, dut.replace("posedge clk", "negedge clk")))
        self.assertIn("書き換える文がありません", problem("hi", 2, 9, dut.replace("hi <= !hi && lo;", "")))
        # Other processes, comparisons and comments leave hi a register of the clock.
        for statement in ("assign w = en;", "always_comb w = hi;", "assign w = (hi <= lo);",
                          "// assign hi = en;", "always_ff @(posedge clk) if (hi <= lo) lo <= 1'b0;"):
            self.assertIsNone(problem("hi", 2, 9, dut.replace("endmodule", statement + "\nendmodule")), statement)

    def test_declarations(self) -> None:
        # The table names each toggle's declaration, with the index of a vector's bit (exit 2 otherwise).
        dut = (C02 / "toggles.sv").read_text(encoding="utf-8")
        table = targets.load(C02 / "targets.json", "targets.json")
        sha = sha256_file(C02 / "toggles.sv")
        targets.check_table(table, "toggles", "clk", sha, dut)
        for target_id, signal, needle in (("q_rise0", "q", "q[0]"), ("r_rise", "q[0]", "宣言がありません")):
            document = json.loads((C02 / "targets.json").read_text(encoding="utf-8"))
            next(r for r in document["targets"] if r["id"] == target_id)["signal"] = signal
            with self.subTest(target_id):
                import tempfile
                with tempfile.TemporaryDirectory() as root:
                    path = Path(root) / "t.json"
                    path.write_text(json.dumps(document), encoding="utf-8")
                    with self.assertRaises(InputError) as caught:
                        targets.check_table(targets.load(path, "t.json"), "toggles", "clk", sha, dut)
                    self.assertIn(needle, caught.exception.message)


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

    def test_c13(self) -> None:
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


if __name__ == "__main__":
    unittest.main()
